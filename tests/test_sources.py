from stellar_dashboard import sources
from relic_planner import reader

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


def test_pick_prefers_a_live_source_then_the_api():
    live_ok = {"ok": True, "connected": True}
    api = {"ok": True, "source": "api"}
    assert sources.pick(live_ok, api)["source"] == "live"
    assert sources.pick(None, api)["source"] == "api"
    got = sources.pick({"connected": False, "why": "closed"}, api)
    assert got["source"] == "api" and got["live_why"] == "closed"
    assert sources.pick({"connected": False, "why": "closed"}, None)["why"] == "closed"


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


def test_api_lab_queue_items_without_building_get_numbered():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [{"building": "Foundry", "level": 30}],
            "labqueue": [{"timer": 15, "total": 100, "done": 0, "started": 1_000_000}]}
    rows = lab_rows_from_api(user, 1_000_000 + 60_000)
    assert [r["name"] for r in rows] == ["Lab queue 1", "Foundry"] and rows[0]["queued"]
    assert rows[1]["unknown"] and rows[1]["built"]


def test_api_level_0_lab_is_built():
    from stellar_dashboard.sources import lab_rows_from_api
    rows = lab_rows_from_api({"laboratory": [{"building": "Fuel Lab", "level": 0}], "labqueue": []}, 0)
    assert rows[0]["built"] and not rows[0].get("unknown")


def test_progress_tab_is_off():
    from stellar_dashboard.game import GameReader
    assert GameReader.PROGRESS_TAB is False


def _lab(name, level, timer=45, inputs=("gold",), min_timer=None):
    b = {"building": name, "level": level, "timer": timer, "currency_use": list(inputs), "material_use": []}
    if min_timer is not None:
        b["min_timer"] = min_timer
    return b


def _q(timer, started, total=100):
    return {"timer": timer, "total": total, "done": 0, "started": started}


def test_queue_timer_shortens_with_level_down_to_the_minimum():
    from stellar_dashboard.sources import queue_timer
    assert queue_timer(_lab("A", 30)) == 42
    assert abs(queue_timer(_lab("B", 332, min_timer=5)) - 11.8) < 1e-9
    assert queue_timer(_lab("C", 250, timer=30)) == 5
    assert queue_timer(_lab("D", 400, timer=30)) == 5


def test_lab_queue_placed_on_the_only_building_with_its_timer():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [_lab("Foundry", 30), _lab("Circuit", 250, timer=30)],
            "labqueue": [_q(5, 1_000_000)]}
    rows = {r["name"]: r for r in lab_rows_from_api(user, 1_000_000 + 60_000)}
    assert set(rows) == {"Foundry", "Circuit"}
    assert rows["Circuit"]["queued"] and not rows["Circuit"].get("guessed")
    assert not rows["Foundry"]["queued"] and not rows["Foundry"].get("unknown")


def test_lab_group_all_busy_gets_one_queue_each_in_start_order():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [_lab("A", 300, min_timer=5), _lab("B", 300, min_timer=5), _lab("Foundry", 30)],
            "labqueue": [_q(15, 2_000_000, total=7), _q(15, 1_000_000, total=9)]}
    rows = {r["name"]: r for r in lab_rows_from_api(user, 1_000_000)}
    assert rows["A"]["queued"] and rows["A"]["guessed"] and rows["A"]["total"] == 9
    assert rows["B"]["queued"] and rows["B"]["guessed"] and rows["B"]["total"] == 7
    assert not rows["Foundry"]["queued"] and not rows["Foundry"].get("unknown")
    assert not any(n.startswith("Lab queue") for n in rows)


def test_lab_group_partly_busy_is_unknown_and_keeps_its_queues():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [_lab("A", 300), _lab("B", 300), _lab("Foundry", 30)],
            "labqueue": [_q(15, 1_000_000)]}
    rows = {r["name"]: r for r in lab_rows_from_api(user, 1_000_000)}
    assert rows["A"]["unknown"] and rows["B"]["unknown"] and not rows["A"]["queued"]
    assert rows["Lab queue 1"]["queued"]
    assert not rows["Foundry"].get("unknown")


def test_lab_queue_matching_no_timer_leaves_unqueued_buildings_unknown():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [_lab("Foundry", 30), _lab("Circuit", 250, timer=30)],
            "labqueue": [_q(5, 1_000_000), _q(17, 1_000_500)]}
    rows = {r["name"]: r for r in lab_rows_from_api(user, 1_000_000)}
    assert rows["Circuit"]["queued"] and rows["Lab queue 1"]["queued"]
    assert rows["Foundry"]["unknown"]


def test_lab_building_without_inputs_is_not_given_a_queue():
    from stellar_dashboard.sources import lab_rows_from_api
    user = {"laboratory": [_lab("Empty", 0, timer=30, inputs=()), _lab("Fuel", 0, timer=30)],
            "labqueue": [_q(30, 1_000_000)]}
    rows = {r["name"]: r for r in lab_rows_from_api(user, 1_000_000)}
    assert rows["Fuel"]["queued"] and not rows["Empty"]["queued"]
