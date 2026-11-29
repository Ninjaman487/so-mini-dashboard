"""The game's official API, with the player's own key."""
from __future__ import annotations

import base64
import ctypes
import gzip
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://steamapi.stellarodyssey.app/api"
KEY_HEADER = "sodyssey-api-key"
ENDPOINTS = {"/public/market": 3600, "/public/solodungeons": 3600}
DAILY = 50


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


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


class GameAPI(threading.Thread):
    def __init__(self, data_dir, enabled: bool = True):
        super().__init__(daemon=True, name="game-api")
        self.keys = KeyFile(Path(data_dir) / "api_key")
        self.key = self.keys.load() if enabled else None
        self.lock = threading.Lock()
        self.bodies: dict[str, tuple[float, object]] = {}
        self.due: dict[str, float] = {}
        self.calls: dict[str, list] = {}
        self.blocked_until = 0.0
        self.status: dict[str, str] = {}
        self.wake = threading.Event()
        self.stop = threading.Event()

    def set_key(self, key: str | None):
        key = (key or "").strip() or None
        self.keys.save(key)
        with self.lock:
            self.key, self.due, self.status, self.blocked_until = key, {}, {}, 0.0
            if not key:
                self.bodies.clear()
        self.wake.set()

    def get(self, ep: str):
        with self.lock:
            return self.bodies.get(ep, (None, None))

    def state(self) -> dict:
        with self.lock:
            return {"set": bool(self.key), "status": dict(self.status),
                    "updated": {k: v[0] for k, v in self.bodies.items()}}

    def _left(self, ep: str, now: float) -> int:
        day = now // 86400
        c = self.calls.get(ep)
        if not c or c[0] != day:
            self.calls[ep] = c = [day, 0, DAILY]
        return min(c[2], DAILY - c[1])

    def _call(self, ep: str, key: str, now: float):
        req = urllib.request.Request(BASE + ep, headers={KEY_HEADER: key, "Accept": "application/json",
                                                         "Accept-Encoding": "gzip", "User-Agent": "so-mini-dashboard"})
        c = self.calls[ep]
        c[1] += 1
        try:
            with _OPENER.open(req, timeout=30) as r:
                raw = r.read(50_000_000)
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                left = r.headers.get("X-Daily-Remaining")
                if left and left.isdigit():
                    c[2] = c[1] + int(left)
                body = json.loads(raw)
            with self.lock:
                self.bodies[ep] = (now, body)
                self.status[ep] = "ok"
            self.due[ep] = now + ENDPOINTS[ep]
        except urllib.error.HTTPError as e:
            retry = e.headers.get("Retry-After") if e.headers else None
            wait = float(retry) if retry and retry.isdigit() else None
            if e.code == 429:
                self.due[ep] = now + wait if wait else _next_utc_midnight(now)
            elif e.code in (401, 403):
                if wait:
                    self.blocked_until = now + wait
                self.due[ep] = now + (wait or 3600)
            else:
                self.due[ep] = now + ENDPOINTS[ep]
            try:
                msg = json.loads(e.read(2000)).get("msg")
            except (OSError, ValueError, AttributeError):
                msg = None
            with self.lock:
                self.status[ep] = msg or f"HTTP {e.code}"
        except (OSError, ValueError) as e:
            self.due[ep] = now + 600
            with self.lock:
                self.status[ep] = str(e)[:120]

    def run(self):
        while not self.stop.is_set():
            now = time.time()
            with self.lock:
                key = self.key
            if key and now >= self.blocked_until:
                for ep in ENDPOINTS:
                    if now >= self.due.get(ep, 0):
                        if self._left(ep, now) > 0:
                            self._call(ep, key, now)
                        else:
                            self.due[ep] = _next_utc_midnight(now)
                        time.sleep(0.5)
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
