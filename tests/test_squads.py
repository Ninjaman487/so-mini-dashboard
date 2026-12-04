import squads.squads as S
from squads.squads import barracks_pct, build, dungeon_pct


def test_barracks_curve_matches_game():
    assert barracks_pct(0) == 0 and barracks_pct(10) == 50 and barracks_pct(20) == 80 and barracks_pct(25) == 90


def test_totals_by_source():
    data = {
        "own": {"name": "Alpha", "buildings": [{"name": "Amplifier", "level": 12}, {"name": "Trainer", "level": 7}],
                "stations": 3},
        "list": [{"name": "Alpha", "members": 8, "max_members": 8, "leader": "a"},
                 {"name": "Beta", "members": 5, "leader": "b"}, {"name": "Gamma", "leader": "c"}],
        "stations": [{"owner": "Alpha", "name": f"S{i}", "system": "X", "parked": True} for i in range(3)]
                    + [{"owner": "Beta", "name": "B1", "system": "Y", "parked": True}],
        "ranks": {"squadronamplifier": [{"squadron": "Beta", "value": 20}, {"squadron": "Beta", "value": 20}],
                  "squadrontrainer": [{"squadron": "Beta", "value": 4}],
                  "squadronbarracks": [{"squadron": "Beta", "value": 15}]},
        "profiles": {"Gamma": {"buildings": [{"name": "Amplifier", "level": 1}, {"name": "Forge", "level": 2}], "stations": 9}},
    }
    v = build(data)
    by = {r["name"]: r for r in v["squads"]}
    a, b, g = by["Alpha"], by["Beta"], by["Gamma"]
    assert a["own"] and a["stations"] == 3
    t = a["total"]
    assert (t["resources"], t["credits"], t["battle_xp"], t["gather_xp"]) == (39, 39, 22, 22)
    assert a["in_enemy_space"]["resources"] == 15
    assert b["total"]["resources"] == 40 + 5 and b["total"]["battle_xp"] == 4 + 5 and b["barracks"] == 65
    # the stations list is authoritative when present, so Gamma has none parked
    assert g["stations"] == 0 and g["total"]["resources"] == 2 and g["forge_chance"] == 6
    assert "Trainer" in g["missing"]
    assert [r["name"] for r in v["squads"]] == ["Beta", "Alpha", "Gamma"]


def test_squad_dungeons_off_by_default():
    assert S.SQUAD_DUNGEONS is False
    a = build({"own": {"name": "A", "buildings": [{"name": "Forge", "level": 10}, {"name": "Iron Graveyard", "level": 5}]},
               "list": [], "stations": []})["squads"][0]
    assert a["total"]["craftron"] == 30 and a["total"]["craft_xp"] == 0 and "Iron Graveyard" not in a["levels"]


def test_dungeon_curve_and_craftron(monkeypatch=None):
    S.SQUAD_DUNGEONS = True
    try:
        _dungeons_on()
    finally:
        S.SQUAD_DUNGEONS = False


def _dungeons_on():
    assert (dungeon_pct(5), dungeon_pct(10), dungeon_pct(20), dungeon_pct(25)) == (25, 45, 75, 85)
    data = {"own": {"name": "A", "buildings": [{"name": "Forge", "level": 10}, {"name": "Iron Graveyard", "level": 5},
                                                {"name": "Ivory Caves", "level": 10}]}, "list": [], "stations": []}
    a = build(data)["squads"][0]
    assert a["total"]["craftron"] == round((1.3 * 1.25 - 1) * 100)   # Forge and Iron Graveyard multiply
    assert a["total"]["craft_xp"] == 25 and a["total"]["resources"] == 45 and a["in_enemy_space"]["resources"] == 45


def test_history_keeps_last_read_per_day(tmp_path):
    from squads.squads import load_history, record_history
    base = {"own": {"name": "A", "buildings": [{"name": "Amplifier", "level": 1}]}, "list": [{"name": "B"}], "stations": []}
    p = tmp_path / "h.jsonl"
    record_history(p, dict(base, now=86400 * 10))
    base["own"]["buildings"][0]["level"] = 3
    record_history(p, dict(base, now=86400 * 10 + 60))
    record_history(p, dict(base, now=86400 * 11))
    days = load_history(p)
    assert [d["day"] for d in days] == ["1970-01-11", "1970-01-12"]
    a = days[0]["squads"]["A"]
    assert a["amp"] == 3 and a["res"] == 6 and a["r_res"] == 1 and a["own"] == 1


def test_unlisted_squads_are_marked_and_unranked(tmp_path):
    from squads.squads import load_history, record_history
    data = {"list": [{"name": "A"}, {"name": "B"}], "stations": [{"owner": "Ghost", "parked": True}],
            "ranks": {"squadronamplifier": [{"squadron": "Ghost", "value": 99}, {"squadron": "A", "value": 5}]}}
    rows = {r["name"]: r for r in build(data)["squads"]}
    assert rows["A"]["listed"] and not rows["Ghost"]["listed"]
    p = tmp_path / "h.jsonl"
    record_history(p, dict(data, now=0))
    snap = load_history(p)[0]
    assert snap["n"] == 2 and snap["squads"]["Ghost"]["gone"] == 1 and "r_res" not in snap["squads"]["Ghost"]
    assert snap["squads"]["A"]["r_res"] == 1


def test_shared_copy_has_no_player_data_and_same_totals():
    import json
    from squads.squads import from_shared, to_shared
    data = {"list": [{"name": "Alpha", "members": 8, "max_members": 8, "leader": "alice", "reputation": 5,
                      "buildings": [{"name": "Amplifier", "level": 12}, {"name": "Trainer", "level": 7}]}],
            "stations": [{"owner": "Alpha", "name": "S1", "system": "X", "parked": True}],
            "ranks": {"squadronbarracks": [{"squadron": "Alpha", "user": "bob", "value": 15}]}}
    shared = {"format": 1, "generated_at": 1.0, "squads": to_shared(data)}
    text = json.dumps(shared)
    assert "alice" not in text and "bob" not in text and "S1" not in text
    assert {r["name"]: r["total"] for r in build(from_shared(shared))["squads"]} == \
           {r["name"]: r["total"] for r in build(data)["squads"]}


def test_own_squadron_from_the_game_api():
    from squads.squads import own_from_user, read_squads_api
    user = {"squadron": {"name": "Wolves"}, "squadronSpaceStations": [{"name": "a"}, {"name": "b"}]}
    assert own_from_user(user) == {"name": "Wolves", "buildings": [], "stations": 2}
    assert own_from_user({"squadron": []}) is None
    d = read_squads_api(user)
    assert d["own"]["name"] == "Wolves" and d["errors"]


class FakeAPI:
    def __init__(self, bodies):
        self.bodies, self.wanted = bodies, {}

    def want(self, ep, every):
        self.wanted[ep] = every

    def get(self, ep):
        return (1000.0, self.bodies[ep]) if ep in self.bodies else (None, None)


def test_squad_bonuses_from_rankings_api():
    api = FakeAPI({
        "/public/rankings": {"rankings": [
            {"key": "sq-amp", "title": "Squadron Amplifier", "scope": "squadron"},
            {"key": "pl-amp", "title": "Amplifier", "scope": "user"},
            {"key": "sq-trn", "title": "Squadron Trainer", "scope": "squadron"},
            {"key": "sq-obs", "title": "Obsidian Dungeon", "scope": "squadron"}]},
        "/public/rankings/sq-amp": {"results": [{"squadron": "Beta", "user": None, "value": {"magnitude1": 20}}]},
        "/public/rankings/sq-trn": {"results": [{"squadron": "Beta", "value": {"magnitude1": 4}}, {"user": "solo"}]},
        "/public/stations": {"stations": [{"squadron": "Beta", "name": "B1", "x": 1, "y": 2}, {"name": "unowned"}]},
    })
    routes = S.api_routes(api)
    assert routes == {"squadronamplifier": "/public/rankings/sq-amp", "squadrontrainer": "/public/rankings/sq-trn"}
    assert all(api.wanted[ep] == S.API_EVERY for ep in ["/public/rankings", "/public/stations", *routes.values()])
    got = S.from_api(api, routes)
    assert got["ranks"]["squadronamplifier"] == [{"squadron": "Beta", "user": None, "value": 20}]
    assert len(got["ranks"]["squadrontrainer"]) == 1
    assert [t["name"] for t in got["stations"]] == ["B1"]
    data = S.read_squads_api(None, api_data=got)
    assert data["source"] == "api" and not data["errors"]
    beta = next(r for r in build(data)["squads"] if r["name"] == "Beta")
    assert beta["levels"].get("amplifier") == 20 or beta["levels"].get("Amplifier") == 20


def test_addon_reads_only_the_game_api(tmp_path):
    from types import SimpleNamespace
    a = S.SquadsAddon(carry_over=(tmp_path / "old.json", tmp_path / "old.jsonl"))
    (tmp_path / "old.jsonl").write_text('{"day":"2026-11-28","t":0,"n":0,"squads":{}}\n')
    reader = SimpleNamespace(api=None)
    a.start(SimpleNamespace(reader=reader, data_home=tmp_path / "home", args=SimpleNamespace(no_shared_data=True)))
    assert len(S.load_history(a.history)) == 1              # history from the older copy carried over
    try:
        a._read()
        assert False, "read without an API key"
    except RuntimeError as exc:
        assert "API key" in str(exc)
    api = FakeAPI({
        "/public/rankings": {"rankings": [{"key": "sq-amp", "title": "Squadron Amplifier", "scope": "squadron"}]},
        "/public/rankings/sq-amp": {"results": [{"squadron": "Beta", "value": {"magnitude1": 20}}]},
        "/public/stations": {"stations": [{"squadron": "Beta", "name": "B1"}]},
        "/public/user": {"squadron": {"name": "Beta"}, "squadronSpaceStations": [{"name": "B1"}]}})
    api.key = "k"
    api.user = lambda: api.get("/public/user")
    reader.api = api
    beta = next(r for r in build(a._read())["squads"] if r["name"] == "Beta")
    assert beta["own"] and beta["stations"] == 1 and beta["total"]["resources"] == 45


def test_member_counts_shared_and_from_an_addon_reader():
    from squads.squads import add_members, from_shared, to_shared
    data = {"list": [{"name": "Alpha", "members": 8, "max_members": 8, "leader": "al"}], "stations": [], "ranks": {}}
    shared = to_shared(data)
    assert shared[0]["members"] == 8 and "leader" not in shared[0]
    assert build(from_shared({"generated_at": 1, "squads": shared}))["squads"][0]["members"] == 8
    d = {"ranks": {"squadronamplifier": [{"squadron": "Alpha", "value": 3}, {"squadron": "Old", "value": 1}]}}
    add_members(d, [{"name": "Alpha", "members": 5, "max_members": 8}])
    rows = {r["name"]: r for r in build(d)["squads"]}
    assert rows["Alpha"]["members"] == 5 and rows["Alpha"]["listed"] and not rows["Old"]["listed"]


def test_own_squadron_with_buildings_from_the_game_api():
    from squads.squads import own_from_user
    user = {"squadron": {"name": "Wolves", "buildings": [{"name": "Barracks", "level": 68}, {"name": "Storage"}, "x"]}}
    own = own_from_user(user)
    assert own["buildings"] == [{"name": "Barracks", "level": 68}, {"name": "Storage", "level": None}]


def test_carry_over_merges_older_days_into_existing_history(tmp_path):
    from types import SimpleNamespace
    home = tmp_path / "home"
    (home / "squads").mkdir(parents=True)
    snap = lambda day, t: '{"day":"%s","t":%s,"n":0,"squads":{}}\n' % (day, t)
    (home / "squads" / "history.jsonl").write_text(snap("2026-11-29", 2) + snap("2026-11-30", 3))
    old = tmp_path / "old.jsonl"
    old.write_text(snap("2026-11-28", 1) + snap("2026-11-30", 3.5) + snap("2026-12-02", 5) + snap("2026-12-02", 6))
    ctx = SimpleNamespace(reader=SimpleNamespace(api=None), data_home=home, args=SimpleNamespace(no_shared_data=True))
    for _ in range(2):      # a second start adds nothing
        a = S.SquadsAddon(carry_over=(tmp_path / "none.json", old))
        a.start(ctx)
    days = S.load_history(a.history)
    assert [d["day"] for d in days] == ["2026-11-28", "2026-11-29", "2026-11-30", "2026-12-02"]
    assert days[2]["t"] == 3 and days[3]["t"] == 6     # existing day kept; the older copy's last read of a new day
    assert len(a.history.read_text().splitlines()) == 4
