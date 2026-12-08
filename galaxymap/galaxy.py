"""Every discovered system, for the Map tab's Full galaxy layer.

The game API's /public/systems lists over a million systems (about 500 MB of JSON), so it is read as a
stream and kept only as position and star type. The packed form, which the page unpacks itself:

    data = base64(zlib(varint deltas of the sorted keys (y << 13 | x), then one star index byte per system)))

A copy is published once a day on this repository's ``data`` branch as ``galaxy.json``. The dashboard
uses that copy while it is at most a day old, and otherwise reads the player's own API (one call).
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import zlib
from pathlib import Path

from stellar_dashboard import net, tasks

SHARED_URL = "https://raw.githubusercontent.com/Ninjaman487/so-mini-dashboard/data/galaxy.json"
FORMAT = 1
MAX_AGE = 24 * 3600            # use a copy while it is at most a day old
SHARED_CHECK = 3600            # look for a newer shared copy at most once an hour
OWN_RETRY = 6 * 3600           # after a failed own read, wait this long before calling again
ROUTE = "/public/systems"

_SYSTEM = re.compile(rb'"star"\s*:\s*"([^"]*)".*?"coordinate_x"\s*:\s*(\d+)\s*,\s*"coordinate_y"\s*:\s*(\d+)(?=\s*[,}])',
                     re.S)


class Packer:
    """Feed it the /public/systems body in pieces; ``result()`` gives the packed galaxy."""

    def __init__(self):
        self.tail = b""
        self.stars: dict[bytes, int] = {}
        self.keys: list[int] = []

    def __call__(self, part: bytes):
        buf = self.tail + part
        end = 0
        for m in _SYSTEM.finditer(buf):
            i = self.stars.setdefault(m.group(1), len(self.stars))
            self.keys.append((int(m.group(3)) << 13 | int(m.group(2))) << 8 | i)
            end = m.end()
        self.tail = buf[end:]
        if len(self.tail) > 1 << 22:          # never hold more than a few MB without a match
            self.tail = self.tail[-(1 << 16):]

    def result(self) -> dict:
        self.keys.sort()
        out, stars, prev = bytearray(), bytearray(), 0
        for k in self.keys:
            pos, star = k >> 8, k & 0xFF
            d, prev = pos - prev, pos
            while d >= 128:
                out.append((d & 127) | 128)
                d >>= 7
            out.append(d)
            stars.append(star)
        names = [s.decode("utf-8", "replace") for s, _ in sorted(self.stars.items(), key=lambda kv: kv[1])]
        return {"count": len(self.keys), "stars": names,
                "data": base64.b64encode(zlib.compress(bytes(out) + bytes(stars), 9)).decode("ascii")}


def unpack(doc: dict) -> list[tuple[int, int, str]]:
    """(x, y, star) of every system in a packed galaxy. Used by the tests."""
    raw = zlib.decompress(base64.b64decode(doc["data"]))
    n, pos, i, out = doc["count"], 0, 0, []
    keys = []
    while len(keys) < n:
        d, shift = 0, 0
        while True:
            b = raw[i]
            i += 1
            d |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        pos += d
        keys.append(pos)
    for k, s in zip(keys, raw[i:i + n]):
        out.append((k & 0x1FFF, k >> 13, doc["stars"][s]))
    return out


def valid(doc) -> bool:
    g = doc.get("galaxy") if isinstance(doc, dict) else None
    return (isinstance(doc, dict) and doc.get("format") == FORMAT
            and isinstance(doc.get("generated_at"), (int, float)) and isinstance(g, dict)
            and isinstance(g.get("count"), int) and isinstance(g.get("stars"), list) and isinstance(g.get("data"), str))


def read_own(api) -> dict:
    """The packed galaxy from the player's own key (one call to /public/systems)."""
    p = Packer()
    why = api.stream(ROUTE, p)
    if why != "ok":
        raise RuntimeError(why)
    if not p.keys:
        raise RuntimeError("no systems in the answer")
    return p.result()


class Galaxy:
    """Keeps the newest packed galaxy on disk, from the shared copy or the player's own API."""

    def __init__(self, cache_dir, api_of, shared: bool = True):
        self.file = Path(cache_dir) / "galaxy.json"
        self.api_of = api_of               # () -> the dashboard's GameAPI, or None
        self.shared = shared
        self.lock = threading.Lock()
        self.doc = None
        self.busy = False
        self.error = None
        self.checked = 0.0                 # last shared download attempt
        self.own_tried = 0.0               # last own API read attempt
        try:
            doc = json.loads(self.file.read_text(encoding="utf-8"))
            if valid(doc):
                self.doc = doc
        except (OSError, ValueError):
            pass

    def _age(self, now):
        return now - self.doc["generated_at"] if self.doc else float("inf")

    def status(self, now: float | None = None) -> dict:
        now = now or time.time()
        with self.lock:
            d = self.doc
            return {"loaded": bool(d), "busy": self.busy, "error": self.error,
                    "count": d["galaxy"]["count"] if d else None, "at": d["generated_at"] if d else None,
                    "source": d.get("source") if d else None, "stale": bool(d) and self._age(now) > MAX_AGE}

    def wanted(self, now: float | None = None):
        """Called when the page shows the layer: starts a background update if one is due."""
        now = now or time.time()
        with self.lock:
            if self.busy or self._age(now) <= MAX_AGE:
                return
            shared_due = self.shared and now - self.checked >= SHARED_CHECK
            own_due = now - self.own_tried >= OWN_RETRY and not tasks.BROWSER
            if not (shared_due or own_due):
                return
            self.busy = True
        tasks.later(self._update, shared_due, own_due, name="galaxy-read")

    def _keep(self, doc, source):
        doc = dict(doc, source=source)
        with self.lock:
            if self.doc and self.doc["generated_at"] > doc["generated_at"]:
                return
            self.doc = doc
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self.file)
        except OSError:
            pass

    def _update(self, shared_due, own_due):
        errors = []
        try:
            now = time.time()
            if shared_due:
                self.checked = now
                try:
                    with net.get(SHARED_URL, {"User-Agent": "so-mini-dashboard"}, 60) as r:
                        doc = json.loads(r.read(30_000_000))
                    if not valid(doc):
                        raise ValueError("unexpected format")
                    self._keep(doc, "shared")
                except Exception as exc:  # noqa: BLE001 - not published yet or offline
                    errors.append(f"shared copy: {exc}")
            if own_due and self._age(time.time()) > MAX_AGE:
                api = self.api_of()
                if api is None:
                    errors.append("your game API: no key")
                else:
                    self.own_tried = time.time()
                    try:
                        at = time.time()
                        self._keep({"format": FORMAT, "generated_at": at, "galaxy": read_own(api)}, "api")
                    except Exception as exc:  # noqa: BLE001 - shown on the page
                        errors.append(f"your game API: {exc}")
            with self.lock:
                self.error = None if self._age(time.time()) <= MAX_AGE else ("; ".join(errors) or None)
        finally:
            with self.lock:
                self.busy = False

    def body(self) -> dict:
        with self.lock:
            d = self.doc
        if not d:
            return {"ok": False}
        g = d["galaxy"]
        return {"ok": True, "at": d["generated_at"], "source": d.get("source"),
                "count": g["count"], "stars": g["stars"], "data": g["data"]}
