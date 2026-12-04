"""Checks GitHub for a newer release."""
from __future__ import annotations

import json
import re

from . import net, tasks

RELEASES = "https://github.com/Ninjaman487/so-mini-dashboard/releases/latest"
API = "https://api.github.com/repos/Ninjaman487/so-mini-dashboard/releases/latest"
EVERY = 6 * 3600


def parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


class UpdateCheck:
    def __init__(self, current: str, enabled: bool = True):
        self.current = current
        self.enabled = enabled
        self.latest: str | None = None
        self.url = RELEASES
        if enabled:
            tasks.every(EVERY, self.check, name="update-check")

    def check(self):
        with net.get(API, {"Accept": "application/vnd.github+json", "User-Agent": "so-mini-dashboard"}, 10) as r:
            doc = json.loads(r.read())
        self.latest = str(doc.get("tag_name") or "") or None
        self.url = doc.get("html_url") or RELEASES

    def state(self) -> dict:
        newer = bool(self.latest) and parse(self.latest) > parse(self.current)
        return {"current": self.current, "latest": self.latest, "newer": newer, "url": self.url}
