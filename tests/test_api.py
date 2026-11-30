import gzip
import io
import json
import urllib.error

from stellar_dashboard import api as A


class Resp(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeServer:
    """Answers like the public API. ``routes[(host, path)] = callable(headers) -> (code, body, headers)``."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def open(self, req, timeout=None):
        i = req.full_url.index("/api/public")
        host, path = req.full_url[:i], req.full_url[i + 4:]
        headers = {k.lower(): v for k, v in req.header_items()}
        self.calls.append((host, path, headers))
        code, body, hdrs = self.routes.get((host, path), lambda h: (404, {"msg": "nope"}, {}))(headers)
        raw = json.dumps(body).encode()
        if code == 200:
            return Resp(gzip.compress(raw), dict(hdrs, **{"Content-Encoding": "gzip"}))
        raise urllib.error.HTTPError(req.full_url, code, "x", hdrs, io.BytesIO(raw))


STEAM, WEB = "https://steamapi.stellarodyssey.app", "https://api.stellarodyssey.app"
MARKET = {"orders": [{"currency": "gold", "prices": [{"hour": 100, "buy": 1, "sell": 2}]}]}


def make(tmp_path, routes, now=1_000_000.0, monkeypatch=None):
    if monkeypatch:
        monkeypatch.setattr(A, "MIN_GAP", 0)
    srv = FakeServer(routes)
    g = A.GameAPI(tmp_path, opener=srv, clock=lambda: now)
    return g, srv


def ok(body, **h):
    return lambda headers: (200, body, h)


def test_finds_the_realm_the_key_belongs_to_and_remembers_it(tmp_path, monkeypatch):
    routes = {(STEAM, "/public/market"): lambda h: (403, {"msg": "Invalid API Key"}, {}),
              (WEB, "/public/market"): ok(MARKET, ETag='"m1"'),
              (WEB, "/public/user"): ok({"data": {"username": "me"}})}
    g, srv = make(tmp_path, routes, monkeypatch=monkeypatch)
    g.set_key("k-123")
    g.step(1_000_000.0)
    assert g.realm == "web" and g.key_problem is None
    assert g.user()[1]["username"] == "me"
    assert all(c[2]["sodyssey-api-key"] == "k-123" for c in srv.calls)
    assert all(c[0] in (STEAM, WEB) for c in srv.calls)
    # a restart keeps the realm, the answers and the schedule: nothing is due yet
    g2, srv2 = make(tmp_path, routes, monkeypatch=monkeypatch)
    assert g2.realm == "web" and g2.user()[1]["username"] == "me"
    srv2.calls.clear()
    g2.step(1_000_000.0 + 60)
    assert srv2.calls == []


def test_a_key_neither_realm_accepts_stops_all_calls(tmp_path, monkeypatch):
    bad = lambda h: (403, {"msg": "Invalid API Key"}, {})
    g, srv = make(tmp_path, {(STEAM, "/public/market"): bad, (WEB, "/public/market"): bad}, monkeypatch=monkeypatch)
    g.set_key("nope")
    g.step(1_000_000.0)
    assert "not accepted" in g.state()["problem"] and len(srv.calls) == 2
    g.step(1_000_000.0 + 3600)
    assert len(srv.calls) == 2


def test_304_is_free_and_sends_the_etag(tmp_path, monkeypatch):
    seen = []

    def market(h):
        seen.append(h.get("if-none-match"))
        return (200, MARKET, {"ETag": '"m1"', "Cache-Control": "max-age=120"}) if len(seen) == 1 else (304, {}, {})
    g, srv = make(tmp_path, {(STEAM, "/public/market"): market}, monkeypatch=monkeypatch)
    g.set_key("k", "steam")
    g.step(1_000_000.0)
    used = g.quota["used"]["/public/market"]
    g.step(1_000_000.0 + 3601)
    assert seen == [None, '"m1"'] and g.quota["used"]["/public/market"] == used
    assert g.get("/public/market")[1] == MARKET


def test_429_is_never_retried_before_the_reset(tmp_path, monkeypatch):
    n = []
    g, srv = make(tmp_path, {(STEAM, "/public/user"): lambda h: (n.append(1), (429, {}, {}))[1]},
                  monkeypatch=monkeypatch)
    g.set_key("k", "steam")
    for t in range(0, 9 * 3600, 600):
        g.step(1_000_000.0 + t)
    assert len(n) == 1


def test_suspension_stops_every_route(tmp_path, monkeypatch):
    until = 1_000_000.0 + 6 * 3600
    g, srv = make(tmp_path, {(STEAM, "/public/user"): lambda h: (403, {"bannedUntil": until}, {"Retry-After": "21600"})},
                  monkeypatch=monkeypatch)
    g.set_key("k", "steam")
    g.step(1_000_000.0)
    n = len(srv.calls)
    assert g.state()["blocked_until"] == until and g.key_problem is None
    g.step(1_000_000.0 + 3600)
    assert len(srv.calls) == n


def test_budget_keeps_a_reserve_and_trusts_the_server_count(tmp_path, monkeypatch):
    g, srv = make(tmp_path, {(STEAM, "/public/user"): ok({"data": {}}, **{"X-Daily-Remaining": "3"})},
                  monkeypatch=monkeypatch)
    g.set_key("k", "steam")
    g.step(1_000_000.0)
    assert g.state()["usage"]["/public/user"] == {"used": 47, "left": 1}
    g.step(1_000_000.0 + 1801)
    calls = [c for c in srv.calls if c[1] == "/public/user"]
    assert len(calls) == 2
    g.step(1_000_000.0 + 3700)         # left would be 3 - 2 reserve - 1 used = 0
    assert len([c for c in srv.calls if c[1] == "/public/user"]) == 2


def test_rankings_share_one_budget():
    assert A.quota_group("/public/rankings/abc") == "/public/rankings"
    assert A.quota_group("/public/market/gold") == "/public/market"
    assert A.quota_group("/public/user") == "/public/user"


def test_minigame_rankings_and_board():
    keys = A.minigame_rankings({"rankings": [{"key": "lvl", "title": "Level"},
                                             {"key": "mg_def", "title": "Stellar Defense", "group": "Minigames"},
                                             {"key": "mg_hw", "title": "Stellar Highway"}]})
    assert keys == {"stellar-defense": "mg_def", "stellar-highway": "mg_hw"}
    b = A.ranking_board({"results": [{"rank": 1, "user": "a", "value": {"magnitude1": 9}},
                                     {"rank": 2, "user": "me", "value": {"magnitude1": 5}}], "totalResults": 2}, "me")
    assert b["top"][0] == {"username": "a", "score": 9, "rank": 1, "wave": None, "kills": None, "seconds": None,
                           "when": None}
    assert b["mine"]["rank"] == 2 and b["total"] == 2


def test_key_never_written_in_plain_text_to_the_cache(tmp_path, monkeypatch):
    g, srv = make(tmp_path, {(STEAM, "/public/market"): ok(MARKET)}, monkeypatch=monkeypatch)
    g.set_key("super-secret-key", "steam")
    g.step(1_000_000.0)
    for f in tmp_path.rglob("*.json"):
        assert "super-secret-key" not in f.read_text()
