"""Shared game data: the solo dungeon entrance list and the squadron list are the same for
every player, so a copy is published in this project's GitHub repository (branch `data`).

The dashboard downloads it at most once an hour and reads the game server itself only when
the published copy is too old. Your own data (stats, logs, relics, your squadron) is always
read from your own game window. Nothing is uploaded; this is one GET to GitHub.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/Ninjaman487/so-mini-dashboard/data/"
CHECK_EVERY = 3600
FORMAT = 1


def valid(doc, key: str) -> bool:
    return (isinstance(doc, dict) and doc.get("format") == FORMAT
            and isinstance(doc.get("generated_at"), (int, float)) and isinstance(doc.get(key), list))


class SharedFeed:
    """One published file, e.g. ``dungeons.json``. ``key`` is the list it must contain."""

    def __init__(self, name: str, key: str, cache_dir, enabled: bool = True):
        self.name, self.key, self.enabled = name, key, enabled
        self.cache = Path(cache_dir) / f"shared_{name}"
        self.lock = threading.Lock()
        self.doc = None
        self.checked = 0.0
        try:
            doc = json.loads(self.cache.read_text(encoding="utf-8"))
            if valid(doc, key):
                self.doc = doc
        except (OSError, ValueError):
            pass

    def _download(self):
        req = urllib.request.Request(BASE + self.name, headers={"User-Agent": "so-mini-dashboard"})
        with urllib.request.urlopen(req, timeout=15) as r:
            doc = json.loads(r.read(20_000_000))
        if not valid(doc, self.key):
            raise ValueError("unexpected format")
        return doc

    def get(self, now: float | None = None):
        """The newest copy, downloading again when the last check is over an hour old."""
        now = now or time.time()
        with self.lock:
            if self.enabled and now - self.checked >= CHECK_EVERY:
                self.checked = now
                try:
                    doc = self._download()
                    if not self.doc or doc["generated_at"] >= self.doc["generated_at"]:
                        self.doc = doc
                        self.cache.parent.mkdir(parents=True, exist_ok=True)
                        self.cache.write_text(json.dumps(doc), encoding="utf-8")
                except Exception:  # noqa: BLE001 - offline or not published yet: read the game instead
                    pass
            return self.doc

    def fresh(self, max_age: float, now: float | None = None):
        """The published copy if it is at most ``max_age`` seconds old, else None."""
        now = now or time.time()
        doc = self.get(now)
        return doc if doc and now - doc["generated_at"] <= max_age else None

    def newer_than(self, used_at: float, max_age: float, now: float | None = None) -> bool:
        """True when a fresh copy newer than the one last used is already downloaded (no network)."""
        now = now or time.time()
        d = self.doc
        return bool(d and now - d["generated_at"] <= max_age and d["generated_at"] > used_at)
