import json
import time

from galaxymap import galaxy as g

SYSTEMS = {"systems": [
    {"star": "K type", "bodies": [{"type": "Belt", "nodeType": "icy"}], "coordinate_x": 875, "coordinate_y": 6125,
     "name": "Aldebaran", "starter": True},
    {"star": "M type", "bodies": [], "coordinate_x": 7000, "coordinate_y": 1, "name": "A", "starter": False},
    {"star": "Black Hole", "bodies": [{"type": "Nebula"}, {"type": "Comet"}], "coordinate_x": 1, "coordinate_y": 7000,
     "name": "B", "starter": False},
    {"star": "M type", "bodies": [], "coordinate_x": 3, "coordinate_y": 1, "name": "C", "starter": False},
]}


def test_pack_survives_any_chunk_split():
    raw = json.dumps(SYSTEMS, separators=(",", ":")).encode()
    want = sorted((s["coordinate_y"], s["coordinate_x"], s["star"]) for s in SYSTEMS["systems"])
    for size in (1, 7, 64, len(raw)):
        p = g.Packer()
        for i in range(0, len(raw), size):
            p(raw[i:i + size])
        doc = p.result()
        assert doc["count"] == 4
        assert sorted((y, x, s) for x, y, s in g.unpack(doc)) == want


class FakeAPI:
    def __init__(self, body, why="ok"):
        self.body, self.why, self.calls = body, why, 0

    def stream(self, ep, sink):
        self.calls += 1
        assert ep == "/public/systems"
        if self.why == "ok":
            sink(json.dumps(self.body).encode())
        return self.why


def test_own_api_used_when_no_shared_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(g.tasks, "later", lambda fn, *a, **k: fn(*a))
    api = FakeAPI(SYSTEMS)
    gal = g.Galaxy(tmp_path, lambda: api, shared=False)
    gal.wanted()
    st = gal.status()
    assert st["loaded"] and st["count"] == 4 and st["source"] == "api" and not st["stale"]
    gal.wanted()                    # fresh: no second call
    assert api.calls == 1
    again = g.Galaxy(tmp_path, lambda: api, shared=False)   # kept on disk
    assert again.status()["count"] == 4 and again.body()["stars"]


def test_fresh_shared_copy_skips_own_call(tmp_path, monkeypatch):
    p = g.Packer()
    p(json.dumps(SYSTEMS).encode())
    doc = {"format": 1, "generated_at": time.time() - 3600, "galaxy": p.result()}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return json.dumps(doc).encode()
    monkeypatch.setattr(g.tasks, "later", lambda fn, *a, **k: fn(*a))
    monkeypatch.setattr(g.net, "get", lambda *a, **k: R())
    api = FakeAPI(SYSTEMS)
    gal = g.Galaxy(tmp_path, lambda: api)
    gal.wanted()
    assert gal.status()["source"] == "shared" and api.calls == 0


def test_stale_shared_copy_falls_back_to_own_api(tmp_path, monkeypatch):
    p = g.Packer()
    p(json.dumps(SYSTEMS).encode())
    old = {"format": 1, "generated_at": time.time() - 3 * 86400, "galaxy": p.result()}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return json.dumps(old).encode()
    monkeypatch.setattr(g.tasks, "later", lambda fn, *a, **k: fn(*a))
    monkeypatch.setattr(g.net, "get", lambda *a, **k: R())
    api = FakeAPI(SYSTEMS)
    gal = g.Galaxy(tmp_path, lambda: api)
    gal.wanted()
    assert api.calls == 1 and gal.status()["source"] == "api" and not gal.status()["stale"]


def test_failed_own_call_keeps_stale_copy_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(g.tasks, "later", lambda fn, *a, **k: fn(*a))
    gal = g.Galaxy(tmp_path, lambda: FakeAPI(None, why="Daily budget used; try again after the reset"), shared=False)
    gal.wanted()
    st = gal.status()
    assert not st["loaded"] and "Daily budget" in st["error"] and not st["busy"]
