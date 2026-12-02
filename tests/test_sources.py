from stellar_dashboard import sources
from relic_planner import reader
from relic_planner.dashboard import keep_stats

USER = {"username": "me", "premium": True,
        "currency": {"credits": 100, "gold": 5, "bad": "x"},
        "materials": [{"name": "ingots", "quantity": 3}],
        "levels": {"battling": {"level": 40, "current_xp": 10, "target_xp": 100}, "gathering": {"level": 7}},
        "actions": {"currentNpc": "pirate", "offlineActionsExpiresAt": 2_000_000},
        "labqueue": [{"building": "Refinery", "timer": 60, "total": 10, "done": 4, "started": 1_000_000}],
        "laboratory": [{"building": "Refinery", "level": 3}, {"building": "Forge", "level": 1}],
        "pet_slots": [{"slot_type": "gathering", "enabled": True, "pet": {"name": "Bo", "level": 2}}],
        "currentSystem": {"name": "Home", "coordinate_x": 0, "coordinate_y": 0},
        "squadronSpaceStations": [{"name": "St", "system": {"coordinate_x": 3, "coordinate_y": 4}}]}


def test_state_from_user_has_the_page_shape():
    s = sources.state_from_user(USER, fetched_at=1_000_100, now=1_000_200)
    assert s["ok"] and s["source"] == "api" and s["currency"] == {"credits": 100, "gold": 5}
    assert s["timers"]["battle"] == {"level": 40, "xp": 10, "xp_target": 100, "active": True,
                                     "offline_until": 2_000_000_000}
    assert s["timers"]["gather"]["level"] == 7 and not s["timers"]["gather"]["active"]
    rows = s["lab_rows"]
    assert rows[0]["name"] == "Refinery" and rows[0]["queued"] and rows[0]["finish_ms"] == (1_000_000 + 600) * 1000
    assert rows[1]["name"] == "Forge" and not rows[1]["queued"]
    assert s["pets"]["slotted"][0]["name"] == "Bo"


def test_pick_prefers_the_live_window_then_the_api():
    win_ok = {"ok": True, "connected": True}
    api = {"ok": True, "source": "api"}
    assert sources.pick(win_ok, api)["source"] == "window"
    got = sources.pick({"connected": False, "why": "no port"}, api)
    assert got["source"] == "api" and got["window_why"] == "no port"
    assert sources.pick({"connected": False, "why": "no port"}, None)["why"] == "no port"


class FakeAPI:
    def __init__(self, routes):
        self.routes = routes

    def get(self, ep):
        return self.routes.get(ep, (None, None))

    def user(self):
        at, body = self.get("/public/user")
        return (at, body["data"]) if body else (None, None)


def test_read_api_gives_the_planner_distances_ran_flags_and_wallet():
    d1 = {"alreadyRan": True, "spawnAt": 1, "closesAt": 9e9, "reward_modifier": 1.2, "playerLocation": "[0,0,0]",
          "system": {"name": "A", "coordinate_x": 3, "coordinate_y": 4}}
    d1["rooms"] = [{"type": "boss", "order": 2}, {"type": "battle", "order": 0}, {"type": "gather", "order": 1}]
    d2 = {"alreadyRan": False, "spawnAt": 2, "closesAt": 9e9, "system": {"name": "Home", "coordinate_x": 0, "coordinate_y": 0}}
    api = FakeAPI({"/public/solodungeons": (500, {"dungeons": [d1, d2]}), "/public/user": (400, {"data": USER})})
    data = reader.read_api(api, known=[{"_id": "real-id", "spawnAt": 2, "system": {"name": "Home"}}], mats=["ingots", "anomaly"])
    a, b = data["dungeons"]
    assert a["already_ran"] and a["dist_here"] == 50 and a["dist_station"] == 0 and a["station_name"] == "St"
    assert not a["in_current_system"] and b["in_current_system"] and b["_id"] == "real-id"
    assert a["_id"].startswith("api:") and "playerLocation" not in a and "rooms" not in a
    assert [x["type"] for x in a["steps"]] == ["battle", "gather", "prefight", "boss"]
    assert [x["type"] for x in reader.steps_from_rooms([{"type": "battle"}, {"type": "prefight"}, {"type": "boss"}])] \
        == ["battle", "prefight", "boss"]
    assert data["wallet"] == {"credits": 100, "ingots": 3, "anomaly": 0} and data["source"] == "api"


def test_api_read_keeps_window_stats_logs_and_todays_runs():
    old = {"stats": {"hp": 1}, "powerups": {"x": 1}, "setup": {}, "relics": 5, "logs": [{"_id": "l"}],
           "daily_runs": 2, "now": 86400 * 10 + 100, "stats_at": 86400 * 10}
    new = {"logs": [], "now": 86400 * 10 + 5000}
    keep_stats(new, old)
    assert new["stats"] == {"hp": 1} and new["logs"] == [{"_id": "l"}] and new["daily_runs"] == 2
    tomorrow = {"logs": [], "now": 86400 * 11 + 5}
    keep_stats(tomorrow, old)
    assert tomorrow["daily_runs"] == 0


def test_solo_from_user_reads_known_field_names():
    out = reader.solo_from_user({"dungeons": {"soloPlayerStats": {"hp": 3}, "soloDailyRuns": 1, "soloRelics": 7}})
    assert out == {"stats": {"hp": 3}, "daily_runs": 1, "relics": 7}
    assert reader.solo_from_user({"dungeons": {}}) == {}


def test_solo_setup_from_user_dungeons():
    dn = {"battling": {"battle_boost": 3, "battle_tier": 47, "radiation_prot": 2, "obsidian_power": 10},
          "gathering": {"gather_boost": 1, "gather_tier": 5, "radiation_prot": 0, "ivory_power": 4},
          "powerups": {"lifeRestore": 2, "equipped": "lifeRestore"}}
    out = reader.solo_from_user({"dungeons": dn})
    assert out["setup"]["battling"]["battle_tier"] == 47 and out["powerups"]["lifeRestore"] == 2
    assert "stats" not in out


def test_dungeons_take_api_entrances_and_only_stats_from_the_window(monkeypatch, tmp_path):
    from relic_planner import dashboard as D
    import relic_planner.reader as R
    d1 = {"alreadyRan": True, "spawnAt": 1, "closesAt": 9e9, "rooms": [{"type": "battle", "order": 0}],
          "system": {"name": "A", "coordinate_x": 3, "coordinate_y": 4}}
    api = FakeAPI({"/public/solodungeons": (500, {"dungeons": [d1]}), "/public/user": (400, {"data": USER})})
    win = {"stats": {"hp": 9}, "daily_runs": 1, "logs": [{"_id": "l"}], "now": 600, "wallet": {"credits": 1},
           "dungeons": [{"_id": "w1", "system": {"name": "A"}, "spawnAt": 1, "voyager_access": True, "already_ran": False}]}
    monkeypatch.setattr(R, "read_game", lambda *a, **k: dict(win))

    class Feed:
        def fresh(self, age):
            return None
    a = D.DungeonsAddon()
    a.reader = type("Rd", (), {"api": api, "capture": None, "CDP": True})()
    a.feed, a.saved, a.replays = Feed(), tmp_path / "last.json", type("Rp", (), {"add_raw": lambda self, x: 0})()
    data = a._read()
    e = data["dungeons"][0]
    assert data["source"] == "api" and data["stats"] == {"hp": 9} and data["daily_runs"] == 1
    assert data["wallet"]["credits"] == 100 and e["already_ran"] and e["voyager_access"] and e["dist_here"] == 50


def test_api_lab_queue_items_without_building_get_numbered():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [{"building": "Foundry", "level": 30}],
            "labqueue": [{"timer": 15, "total": 100, "done": 0, "started": 1_000_000}]}
    rows = lab_rows_from_api(user, 1_000_000 + 60_000)
    assert [r["name"] for r in rows] == ["Lab queue 1", "Foundry"] and rows[0]["queued"]


def test_public_reader_does_not_read_the_game_window():
    from stellar_dashboard.game import GameReader
    assert GameReader.LIVE_WINDOW is False


def test_progress_tab_is_off_in_the_public_build():
    from stellar_dashboard.game import GameReader
    assert GameReader.PROGRESS_TAB is False
