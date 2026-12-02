"""Keeps the game server's answers to requests the game itself makes. Sends no requests."""
from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from urllib.parse import urlparse

from . import cdp as cdplib

API_BASE = "https://steamgame.stellarodyssey.app"
KEEP = ("/api/minigames/", "/api/dungeons/solodungeons", "/api/dungeons/solodungeonlogs",
        "/api/dungeons/solodungeonreplay/", "/api/squadrons/all", "/api/rankings/player/",
        "/api/player/publicprofile/")
MAX_ITEMS = 400


class Capture(threading.Thread):
    def __init__(self, port: int | None = None, user_data: str | None = None):
        super().__init__(daemon=True, name="capture")
        self.port_arg, self.user_data = port, user_data
        self.lock = threading.Lock()
        self.items: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self.stop = threading.Event()

    def put(self, url: str, body, at: float | None = None):
        with self.lock:
            self.items.pop(url, None)
            self.items[url] = (at or time.time(), body)
            while len(self.items) > MAX_ITEMS:
                self.items.popitem(last=False)

    def find(self, prefix: str, exact: bool = False) -> list[tuple[str, float, object]]:
        """Kept answers whose path (``exact``) or path and query start with ``prefix``, newest first."""
        with self.lock:
            rows = list(self.items.items())
        out = [(u, t, b) for u, (t, b) in rows if (u.split("?")[0] == prefix if exact else u.startswith(prefix))]
        return sorted(out, key=lambda r: r[1], reverse=True)

    def get(self, path: str):
        rows = self.find(path, exact=True)
        return (rows[0][1], rows[0][2]) if rows else (None, None)

    def newest(self, prefixes) -> float:
        with self.lock:
            return max((t for u, (t, _) in self.items.items() if u.startswith(tuple(prefixes))), default=0.0)

    def run(self):
        while not self.stop.is_set():
            try:
                self._listen()
            except Exception:  # noqa: BLE001 - the game may be closed; try again
                pass
            self.stop.wait(5)

    def _listen(self):
        port = cdplib.find_port(self.user_data, self.port_arg)
        if not port:
            return
        target = cdplib.pick_game_target(cdplib.page_targets(port))
        if not target:
            return
        ws_url = target["webSocketDebuggerUrl"]
        if urlparse(ws_url).hostname not in cdplib.LOCAL_HOSTS or cdplib.websocket is None:
            return
        ws = cdplib.websocket.create_connection(ws_url, timeout=1.0, suppress_origin=True, skip_utf8_validation=True)
        seq, wanted, asked = 1, {}, {}
        try:
            ws.send(json.dumps({"id": seq, "method": "Network.enable", "params": {}}))
            while not self.stop.is_set():
                try:
                    msg = json.loads(ws.recv())
                except cdplib.websocket.WebSocketTimeoutException:
                    continue
                method, p = msg.get("method"), msg.get("params") or {}
                if method == "Network.requestWillBeSent":
                    req = p.get("request") or {}
                    url = req.get("url") or ""
                    if req.get("method") == "GET" and url.startswith(API_BASE + "/api/"):
                        path = url[len(API_BASE):]
                        if path.startswith(KEEP):
                            wanted[p.get("requestId")] = path
                elif method == "Network.responseReceived":
                    if p.get("requestId") in wanted and (p.get("response") or {}).get("status") != 200:
                        wanted.pop(p.get("requestId"), None)
                elif method == "Network.loadingFinished" and p.get("requestId") in wanted:
                    seq += 1
                    asked[seq] = wanted.pop(p["requestId"])
                    ws.send(json.dumps({"id": seq, "method": "Network.getResponseBody",
                                        "params": {"requestId": p["requestId"]}}))
                elif method == "Network.loadingFailed":
                    wanted.pop(p.get("requestId"), None)
                elif msg.get("id") in asked:
                    path = asked.pop(msg["id"])
                    r = msg.get("result") or {}
                    if r.get("body") and not r.get("base64Encoded"):
                        try:
                            self.put(path, json.loads(r["body"]))
                        except ValueError:
                            pass
                if len(wanted) > 500:
                    wanted.clear()
        finally:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass


class NoCapture:
    """Stands in for Capture where the game window is never read: keeps nothing, finds nothing."""

    def start(self):
        pass

    def put(self, url: str, body, at: float | None = None):
        pass

    def find(self, prefix: str, exact: bool = False) -> list:
        return []

    def get(self, path: str):
        return None, None

    def newest(self, prefixes) -> float:
        return 0.0
