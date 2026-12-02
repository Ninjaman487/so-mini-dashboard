"""The public build never connects to the game window's DevTools port."""
import json
import time

import pytest

from relic_planner import dashboard as D
from relic_planner import reader as R
from relic_planner.view import build
from stellar_dashboard import capture as C
from stellar_dashboard import cdp as cdplib
from stellar_dashboard import game as G
from tests.test_solo_stats import USER


def _no_window(*a, **k):
    raise AssertionError("the game window must not be touched")


def test_public_reader_has_no_cdp_and_no_capture(monkeypatch):
    monkeypatch.setattr(cdplib, "find_port", _no_window)
    monkeypatch.setattr(cdplib, "page_targets", _no_window)
    monkeypatch.setattr(C.Capture, "start", _no_window)
    r = G.GameReader(interval=0.05)
    assert G.GameReader.CDP is False and not r.live_window
    assert isinstance(r.capture, C.NoCapture) and r.capture.get("/api/minigames/x") == (None, None)
    with pytest.raises(cdplib.CDPError):
        r._connect()
    r.start()
    time.sleep(0.3)
    r.stop.set()
    snap = r.snapshot()
    assert snap["cdp"] is False and snap["live_window"] is False


def test_live_window_needs_cdp():
    class Live(G.GameReader):
        LIVE_WINDOW = True
    assert not Live().live_window
    assert Live.CDP is False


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
    a.reader = type("Rd", (), {"api": api, "capture": None})()    # the public reader: no CDP attribute set
    a.feed, a.saved = Feed(), tmp_path / "last.json"
    a.replays = type("Rp", (), {"add_raw": _no_window, "known": lambda self: []})()
    a.predictions = type("P", (), {"load": lambda self: [], "record": lambda self, *x: None})()
    return a


def test_dungeons_plan_from_the_api_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "read_game", _no_window)
    monkeypatch.setattr(R.cdplib, "find_port", _no_window)
    user = dict(USER, currentSystem={"name": "Home", "coordinate_x": 0, "coordinate_y": 0},
                currency={"credits": 10**9}, dungeons=dict(USER["dungeons"], powerups={"lifeRestore": 1}))
    d1 = {"alreadyRan": False, "spawnAt": time.time() - 60, "closesAt": time.time() + 9000, "reward_modifier": 10,
          "difficulty_modifier": 0, "rooms": [{"type": "battle", "order": 0}, {"type": "boss", "order": 1}],
          "system": {"name": "A", "coordinate_x": 3, "coordinate_y": 4}}
    api = FakeAPI({"/public/solodungeons": (500, {"dungeons": [d1]}), "/public/user": (400, {"data": user})})
    a = _addon(api, tmp_path)
    assert not a.window
    a._update()
    assert a.error is None, a.error
    assert a.data["api_only"] and a.data["source"] == "api" and a.data["stats_source"] == "api"
    assert a.data["stats"]["highest_cleared"] == 12 and not a.data.get("logs")
    v = build(a.data)
    assert v["ok"] and v["api_only"] and not v["runs_known"] and v["relics_held"] is None
    assert v["start_level"] == 2 and v["entrances"][0]["system"] == "A"       # highest clear 12, less 10
    body, _, code = a.handle_get("/api/dungeons/replays", {})
    assert json.loads(body)["runs"] == []


def test_dungeons_without_a_key_or_stats_say_so_without_the_game_window(tmp_path):
    a = _addon(None, tmp_path)
    a._update()
    assert "API key" in a.error
    user = {k: v for k, v in USER.items() if k != "ship"}
    a = _addon(FakeAPI({"/public/user": (400, {"data": user})}), tmp_path)
    a._update()
    v = build(a.data)
    assert not v["ok"] and "game API" in v["why"] and "window" not in v["why"] and "Steam app" not in v["why"]


def test_a_saved_window_read_is_not_shown_by_the_public_build(tmp_path):
    a = D.DungeonsAddon()
    home = tmp_path / "home"
    (home / "dungeons").mkdir(parents=True)
    (home / "dungeons" / "last_read.json").write_text(json.dumps({"source": "window", "stats": {"hp": 1}, "now": 1}))
    ctx = type("Ctx", (), {"args": type("A", (), {"no_shared_data": True, "import_replays": None})(),
                           "reader": type("Rd", (), {"api": None})(), "data_home": str(home)})()
    a.start(ctx)
    assert a.data is None


def test_public_panel_does_not_send_you_to_the_game_window():
    html = D.PANEL.read_text(encoding="utf-8")
    sub = html.split('id="dgsub">', 1)[1].split("<", 1)[0]
    assert "game API" in sub and "in the game" not in sub
    for card in ("Relic tracker", "Replay", "Checks"):
        assert f'class="card dg-win" hidden><h2>{card}' in html
