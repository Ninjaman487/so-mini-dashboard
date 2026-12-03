"""The reader and the Dungeons tab from the game API."""
import json
import time

from relic_planner import dashboard as D
from relic_planner.view import build
from stellar_dashboard import game as G
from tests.test_solo_stats import USER


def test_reader_runs_without_a_live_source():
    r = G.GameReader(interval=0.05)
    assert r._live_state(0) is None
    r.start()
    time.sleep(0.2)
    r.stop.set()
    snap = r.snapshot()
    assert snap["live"] is None and "API key" in snap["game"]["why"] or "data folder" in snap["game"]["why"]


class FakeAPI:
    key = "k"

    def __init__(self, routes):
        self.routes = routes

    def get(self, ep):
        return self.routes.get(ep, (None, None))

    def user(self):
        at, body = self.get("/public/user")
        return (at, body["data"]) if body else (None, None)


class Feed:
    def fresh(self, age):
        return None


def _addon(api, tmp_path):
    a = D.DungeonsAddon()
    a.reader = type("Rd", (), {"api": api})()
    a.feed, a.saved = Feed(), tmp_path / "last.json"
    return a


def test_dungeons_plan_from_the_api(tmp_path):
    user = dict(USER, currentSystem={"name": "Home", "coordinate_x": 0, "coordinate_y": 0},
                currency={"credits": 10**9}, dungeons=dict(USER["dungeons"], powerups={"lifeRestore": 1}))
    d1 = {"alreadyRan": False, "spawnAt": time.time() - 60, "closesAt": time.time() + 9000, "reward_modifier": 10,
          "difficulty_modifier": 0, "rooms": [{"type": "battle", "order": 0}, {"type": "boss", "order": 1}],
          "system": {"name": "A", "coordinate_x": 3, "coordinate_y": 4}}
    api = FakeAPI({"/public/solodungeons": (500, {"dungeons": [d1]}), "/public/user": (400, {"data": user})})
    a = _addon(api, tmp_path)
    a._update()
    assert a.error is None, a.error
    assert a.data["source"] == "api" and a.data["stats_computed"] and a.data["stats"]["highest_cleared"] == 12
    v = build(a.data)
    assert v["ok"] and not v["runs_known"] and v["relics_held"] is None
    assert v["start_level"] == 2 and v["entrances"][0]["system"] == "A" and v["plan"]   # highest clear 12, less 10
    body, _, _ = a.handle_get("/api/dungeons", {})
    assert json.loads(body)["ok"]
    assert a.handle_get("/api/dungeons/replays", {}) is None


def test_dungeons_without_a_key_or_stats_say_so(tmp_path):
    a = _addon(None, tmp_path)
    a._update()
    assert "API key" in a.error
    user = {k: v for k, v in USER.items() if k != "ship"}
    a = _addon(FakeAPI({"/public/user": (400, {"data": user})}), tmp_path)
    a._update()
    v = build(a.data)
    assert not v["ok"] and "game API" in v["why"] and "Steam app" not in v["why"]


def test_an_older_saved_read_is_not_shown(tmp_path):
    home = tmp_path / "home"
    (home / "dungeons").mkdir(parents=True)
    (home / "dungeons" / "last_read.json").write_text(json.dumps({"source": "other", "stats": {"hp": 1}, "now": 1}))
    a = D.DungeonsAddon()
    a.start(type("Ctx", (), {"args": type("A", (), {"no_shared_data": True})(),
                             "reader": type("Rd", (), {"api": None})(), "data_home": str(home)})())
    assert a.data is None

