"""The game's official public API, read with the player's own key.

Steam realm only: https://steamapi.stellarodyssey.app (the Steam account, whether played in the app or a browser).
Every route is a GET. Each route has its own budget of 50 calls per key per UTC day; a 304 is free.
Calls over the budget are counted too, and over 100 of them in an hour suspend the key for 6 hours,
so this client never retries a 429 and stops calling once a budget is spent.
"""
from __future__ import annotations

import base64
import ctypes
import gzip
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

from . import net

BASE = "https://steamapi.stellarodyssey.app/api"
KEY_HEADER = "sodyssey-api-key"
DAILY = 50
RESERVE = 2              # calls per route left unused, so a clock skew never tips a route over
MIN_GAP = 0.3            # seconds between calls (the API allows 5 a second per IP)
# Route -> seconds between calls. Market and rankings answer with Cache-Control, which wins when longer.
ENDPOINTS = {"/public/user": 1800, "/public/solodungeons": 1800, "/public/market": 3600,
             "/public/colonies": 3600}
RANKINGS_EVERY = 2 * 3600
QUOTA_GROUP = {"/public/market/": "/public/market", "/public/rankings/": "/public/rankings"}
# The minigame rankings the Progress tab shows, matched against the titles /public/rankings lists.
MINIGAME_TITLES = {"stellar-defense": "defense", "stellar-doom": "doom", "stellar-highway": "highway"}


class _Blob(ctypes.Structure):
    _fields_ = [("n", ctypes.c_uint32), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt = ctypes.windll.crypt32
    src = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("could not read or save the API key")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        ctypes.windll.kernel32.LocalFree(out.p)


class KeyFile:
    """The key, encrypted for this Windows account (DPAPI); owner-only file elsewhere."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> str | None:
        try:
            raw = base64.b64decode(self.path.read_bytes())
            return (_dpapi(raw, False) if os.name == "nt" else raw).decode()
        except (OSError, ValueError):
            return None

    def save(self, key: str | None):
        if not key:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = _dpapi(key.encode(), True) if os.name == "nt" else key.encode()
        self.path.write_bytes(base64.b64encode(raw))
        if os.name != "nt":
            os.chmod(self.path, 0o600)


def _next_utc_midnight(now: float) -> float:
    return (now // 86400 + 1) * 86400


def _max_age(cache_control: str | None) -> float | None:
    m = re.search(r"max-age=(\d+)", cache_control or "")
    return float(m.group(1)) if m else None


def quota_group(ep: str) -> str:
    for prefix, group in QUOTA_GROUP.items():
        if ep.startswith(prefix):
            return group
    return ep


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


class GameAPI(threading.Thread):
    """Polls the routes the dashboard uses, keeps every answer on disk, and spends no call it can avoid.

    ``get(route)`` returns ``(fetched_at, body)`` from memory, never from the network.
    """

    def __init__(self, data_dir, enabled: bool = True, opener=None, clock=time.time):
        super().__init__(daemon=True, name="game-api")
        self.dir = Path(data_dir)
        self.keys = KeyFile(self.dir / "api_key")
        self.opener = opener or net.OPENER
        self.clock = clock
        self.lock = threading.Lock()
        self.key = self.keys.load() if enabled else None
        self.cfg = self._load_json(self.dir / "api_settings.json") or {}
        self.bodies: dict[str, tuple[float, object]] = {}
        self.etags: dict[str, str] = {}
        self.due: dict[str, float] = {}
        self.status: dict[str, str] = {}
        self.extra: dict[str, float] = {}                         # wanted routes beyond ENDPOINTS
        self.quota = {"day": None, "used": {}, "left": {}}
        self.blocked_until = 0.0
        self.key_problem = None
        self.last_call = 0.0
        self.wake = threading.Event()
        self.stop = threading.Event()
        self._load_cache()

    # -- settings and cache on disk
    @staticmethod
    def _load_json(path: Path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _key_id(self) -> str | None:
        return _fingerprint(self.key) if self.key else None

    def _cache_dir(self) -> Path:
        return self.dir / "api_cache"

    def _load_cache(self):
        d = self._cache_dir()
        if not self.key or self.cfg.get("key_id") != self._key_id():
            return
        q = self._load_json(d / "_quota.json")
        if isinstance(q, dict) and q.get("day") == self.clock() // 86400:
            self.quota = {"day": q["day"], "used": dict(q.get("used") or {}), "left": dict(q.get("left") or {})}
        self.blocked_until = float((q or {}).get("blocked_until") or 0)
        if isinstance((q or {}).get("due"), dict):
            self.due.update({k: float(v) for k, v in q["due"].items() if isinstance(v, (int, float))})
        for f in d.glob("*.json"):
            if f.name.startswith("_"):
                continue
            c = self._load_json(f)
            if isinstance(c, dict) and isinstance(c.get("route"), str) and "body" in c:
                self.bodies[c["route"]] = (float(c.get("at") or 0), c["body"])
                if c.get("etag"):
                    self.etags[c["route"]] = c["etag"]
                if c.get("due"):
                    self.due[c["route"]] = float(c["due"])

    def _save_cfg(self):
        self.cfg = {"key_id": self._key_id()}
        self._write(self.dir / "api_settings.json", self.cfg)

    def _save_route(self, ep: str):
        d = self._cache_dir()
        at, body = self.bodies.get(ep, (0, None))
        name = re.sub(r"[^a-z0-9]+", "_", ep.lower()).strip("_") + ".json"
        self._write(d / name, {"route": ep, "at": at, "etag": self.etags.get(ep), "due": self.due.get(ep),
                               "body": body})

    def _save_quota(self):
        d = self._cache_dir()
        if self.key:
            self._write(d / "_quota.json", dict(self.quota, blocked_until=self.blocked_until, due=self.due))

    @staticmethod
    def _write(path: Path, obj):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    # -- public
    def set_key(self, key: str | None):
        key = (key or "").strip() or None
        self.keys.save(key)
        with self.lock:
            self.key = key
            self.bodies.clear()
            self.etags.clear()
            self.due, self.status, self.blocked_until, self.key_problem = {}, {}, 0.0, None
            self.quota = {"day": None, "used": {}, "left": {}}
            if key:
                self._save_cfg()
                self._load_cache()
        self.wake.set()

    def want(self, ep: str, every: float):
        """Ask for another route (a ranking, for instance) to be kept fresh."""
        with self.lock:
            if self.extra.get(ep) != every:
                self.extra[ep] = every
                self.wake.set()

    def get(self, ep: str):
        with self.lock:
            return self.bodies.get(ep, (None, None))

    def user(self):
        """``(fetched_at, data)`` of /public/user, or ``(None, None)``."""
        at, body = self.get("/public/user")
        data = body.get("data") if isinstance(body, dict) else None
        return (at, data) if isinstance(data, dict) else (None, None)

    def state(self) -> dict:
        with self.lock:
            now = self.clock()
            groups = sorted({quota_group(e) for e in list(ENDPOINTS) + list(self.extra)})
            usage = {g: {"used": self.quota["used"].get(g, 0), "left": self._left(g, now)} for g in groups}
            return {"set": bool(self.key), "problem": self.key_problem,
                    "blocked_until": self.blocked_until if self.blocked_until > now else None,
                    "status": dict(self.status), "usage": usage, "limit": DAILY,
                    "resets": _next_utc_midnight(now),
                    "updated": {k: v[0] for k, v in self.bodies.items()}}

    # -- budget
    def _roll_day(self, now: float):
        day = now // 86400
        if self.quota["day"] != day:
            self.quota = {"day": day, "used": {}, "left": {}}

    def _left(self, group: str, now: float) -> int:
        self._roll_day(now)
        used = self.quota["used"].get(group, 0)
        left = DAILY - used
        told = self.quota["left"].get(group)
        if told is not None:
            left = min(left, told)
        return max(0, left - RESERVE)

    # -- one call
    def _request(self, base: str, ep: str, key: str, etag: str | None):
        headers = {KEY_HEADER: key, "Accept": "application/json", "Accept-Encoding": "gzip",
                   "User-Agent": "so-mini-dashboard"}
        if etag:
            headers["If-None-Match"] = etag
        wait = MIN_GAP - (time.monotonic() - self.last_call)
        if wait > 0:
            time.sleep(wait)
        self.last_call = time.monotonic()
        return self.opener.open(urllib.request.Request(base + ep, headers=headers), timeout=60)

    def _call(self, ep: str, now: float, every: float):
        """Returns "ok", "notmodified", "badkey", "network" or "error"."""
        with self.lock:
            key, etag = self.key, self.etags.get(ep)
        group = quota_group(ep)
        self.quota["used"][group] = self.quota["used"].get(group, 0) + 1
        try:
            with self._request(BASE, ep, key, etag) as r:
                raw = r.read(300_000_000)
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                self._note_budget(group, r.headers)
                body = json.loads(raw)
                age = _max_age(r.headers.get("Cache-Control"))
                with self.lock:
                    self.bodies[ep] = (now, body)
                    if r.headers.get("ETag"):
                        self.etags[ep] = r.headers["ETag"]
                    self.status[ep] = "ok"
                self.due[ep] = now + max(every, age or 0)
                self._save_route(ep)
                return "ok"
        except urllib.error.HTTPError as e:
            headers = e.headers or {}
            retry = headers.get("Retry-After")
            wait = float(retry) if retry and str(retry).isdigit() else None
            try:
                payload = json.loads(e.read(4000) or b"{}")
            except (OSError, ValueError):
                payload = {}
            msg = payload.get("msg") if isinstance(payload, dict) else None
            if e.code == 304:
                self.quota["used"][group] -= 1                 # free
                age = _max_age(headers.get("Cache-Control"))
                with self.lock:
                    at, body = self.bodies.get(ep, (now, None))
                    self.bodies[ep] = (now, body)
                    self.status[ep] = "ok"
                self.due[ep] = now + max(every, age or 0)
                self._save_route(ep)
                return "notmodified"
            self._note_budget(group, headers)
            if e.code == 429:
                self.quota["left"][group] = 0
                self.due[ep] = now + wait if wait else _next_utc_midnight(now)
                status = "Daily limit reached; waits for the reset"
            elif e.code == 403 and isinstance(payload, dict) and payload.get("bannedUntil"):
                until = float(payload["bannedUntil"])
                self.blocked_until = until / (1000 if until > 1e11 else 1)
                status = "Key suspended by the game until the time shown"
            elif e.code in (401, 403):
                with self.lock:
                    self.key_problem = ("Key not accepted by the Steam game API: " + (msg or f"HTTP {e.code}")
                                        + ". Paste the key from your Steam account's Profile.")
                return "badkey"
            elif e.code == 404:
                self.due[ep] = now + 86400
                status = "Not available"
            else:
                self.due[ep] = now + min(every, 900)
                status = msg or f"HTTP {e.code}"
            with self.lock:
                self.status[ep] = status
            return "error"
        except (OSError, ValueError) as e:
            self.quota["used"][group] -= 1                     # never reached the server
            self.due[ep] = now + 600
            with self.lock:
                self.status[ep] = f"Network: {str(e)[:100]}"
            return "network"
        finally:
            self._save_quota()

    def stream(self, ep: str, sink, chunk: int = 1 << 20) -> str:
        """One call for a route too large to keep in memory: hands the decompressed body to ``sink``
        piece by piece. Counts against the same daily budget. Returns "ok" or why it did not call."""
        now = self.clock()
        with self.lock:
            key, problem = self.key, self.key_problem
        if not key:
            return "No API key"
        if problem or now < self.blocked_until:
            return problem or "Key suspended by the game"
        self._roll_day(now)
        group = quota_group(ep)
        if self._left(group, now) <= 0:
            return "Daily budget used; try again after the reset"
        self.quota["used"][group] = self.quota["used"].get(group, 0) + 1
        try:
            with self._request(BASE, ep, key, None) as r:
                self._note_budget(group, r.headers)
                unzip = zlib.decompressobj(31) if r.headers.get("Content-Encoding") == "gzip" else None
                while True:
                    part = r.read(chunk)
                    if not part:
                        break
                    sink(unzip.decompress(part) if unzip else part)
                if unzip:
                    sink(unzip.flush())
            with self.lock:
                self.status[ep] = "ok"
            return "ok"
        except urllib.error.HTTPError as e:
            self._note_budget(group, e.headers or {})
            if e.code == 429:
                self.quota["left"][group] = 0
            why = f"HTTP {e.code}"
        except (OSError, ValueError, zlib.error) as e:
            why = f"Network: {str(e)[:100]}"
        finally:
            self._save_quota()
        with self.lock:
            self.status[ep] = why
        return why

    def _note_budget(self, group: str, headers):
        left = headers.get("X-Daily-Remaining") if headers else None
        if left is not None and str(left).isdigit():
            self.quota["left"][group] = int(left)
            self.quota["used"][group] = max(self.quota["used"].get(group, 0), DAILY - int(left))

    def step(self, now: float | None = None):
        """Make every call that is due. Returns how many calls went out."""
        now = now or self.clock()
        with self.lock:
            key, problem = self.key, self.key_problem
            routes = dict(ENDPOINTS)
            routes.update(self.extra)
        if not key or problem or now < self.blocked_until:
            return 0
        self._roll_day(now)
        n = 0
        for ep, every in routes.items():
            if self.stop.is_set() or self.key_problem or now < self.blocked_until:
                break
            if now < self.due.get(ep, 0):
                continue
            if self._left(quota_group(ep), now) <= 0:
                self.due[ep] = _next_utc_midnight(now) + 60
                with self.lock:
                    self.status[ep] = "Daily budget used; next call after the reset"
                continue
            self._call(ep, now, every)
            n += 1
        return n

    def run(self):
        while not self.stop.is_set():
            try:
                self.step()
            except Exception as exc:  # noqa: BLE001 - keep the thread alive
                with self.lock:
                    self.status["_"] = str(exc)[:120]
            self.wake.wait(30)
            self.wake.clear()


def market_rows(body) -> dict:
    """Newest hourly buy and sell price per currency from /public/market."""
    orders = body.get("orders") if isinstance(body, dict) else body
    out = {}
    for o in orders if isinstance(orders, list) else []:
        if not isinstance(o, dict) or not isinstance(o.get("prices"), list):
            continue
        pts = [p for p in o["prices"] if isinstance(p, dict) and p.get("hour") is not None]
        if not pts or not o.get("currency"):
            continue
        p = max(pts, key=lambda p: float(p["hour"]))
        at = float(p["hour"]) / (1000 if float(p["hour"]) > 1e11 else 1)
        name = str(o["currency"]).strip().lower().replace(" ", "_")
        out[name] = {"ok": True, "at": at, "source": "api",
                     "buy": [{"price": p["buy"]}] if p.get("buy") is not None else [],
                     "sell": [{"price": p["sell"]}] if p.get("sell") is not None else []}
    return out


def minigame_rankings(body) -> dict:
    """{minigame: ranking key} for the minigame leaderboards listed by /public/rankings."""
    out = {}
    rows = body.get("rankings") if isinstance(body, dict) else None
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("key"):
            continue
        text = f"{r.get('key')} {r.get('title')} {r.get('group')}".lower()
        for game, word in MINIGAME_TITLES.items():
            if word in text and game not in out:
                out[game] = str(r["key"])
    return out


def keyed_rankings(body, titles: dict, scope: str | None = None) -> dict:
    """{our name: ranking key} for the rankings whose title contains each word in ``titles`` ({our name: word})."""
    out = {}
    rows = body.get("rankings") if isinstance(body, dict) else None
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("key") or (scope and r.get("scope") != scope):
            continue
        text = f"{r.get('key')} {r.get('title')}".lower()
        for name, word in titles.items():
            if word.lower() in text and name not in out:
                out[name] = str(r["key"])
    return out


def ranking_board(body, me: str | None) -> dict | None:
    """A /public/rankings/{key} answer in the Progress tab's leaderboard shape."""
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        return None

    def row(e):
        v = e.get("value") or {}
        return {"username": e.get("user"), "score": v.get("magnitude1"), "rank": e.get("rank"),
                "wave": None, "kills": None, "seconds": None, "when": None}
    rows = [e for e in body["results"] if isinstance(e, dict)]
    mine = next((e for e in rows if me and e.get("user") == me), None)
    return {"ok": True, "top": [row(e) for e in rows[:5]], "mine": row(mine) if mine else None,
            "total": body.get("totalResults"), "source": "api", "generated_at": body.get("generatedAt")}
