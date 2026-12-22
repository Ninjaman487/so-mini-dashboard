"""What the page asks for, answered the same way by the local server and in a browser."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import __version__

PAGE = Path(__file__).with_name("page.html")


def build_page(token: str, addons=()) -> str:
    page = PAGE.read_text(encoding="utf-8").replace("__SD_TOKEN__", token)
    extra = "".join(a.page() or "" for a in addons)
    return page.replace("</body>", extra + "\n</body>", 1) if extra else page


def builtin_addons() -> list:
    from relic_planner.dashboard import DungeonsAddon
    from squads.squads import SquadsAddon
    from crafts.crafts import CraftsAddon
    from galaxymap.galaxymap import MapAddon
    from squadstats.squadstats import SquadStatsAddon
    from craftlevels.craft_levels import CraftLevelsAddon
    return [DungeonsAddon(), SquadsAddon(), CraftsAddon(), MapAddon(), SquadStatsAddon(), CraftLevelsAddon()]


def make_parser(addons=()) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="stellar_dashboard",
                                 description="Stellar Odyssey dashboard: read-only game data on a local page")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--port", type=int, default=8766, help="Dashboard port on 127.0.0.1 (default 8766)")
    ap.add_argument("--open", action="store_true", help="Open the dashboard in your browser")
    ap.add_argument("--poll", type=float, default=5.0, help="Seconds between game reads (default 5)")
    ap.add_argument("--no-market", action="store_true", help="Do not show market prices")
    ap.add_argument("--data", help="Folder for saved price and net-worth history (default: per-user SOMiniDashboard folder)")
    ap.add_argument("--no-update-check", action="store_true", help="Do not check GitHub for a newer release")
    for a in addons:
        a.add_arguments(ap)
    return ap


def _json(obj, code=200):
    return json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json", code


class App:
    def __init__(self, reader, addons=(), updates=None):
        self.reader, self.addons, self.updates = reader, list(addons), updates

    def get(self, path: str, query: dict):
        """``(body, content type, status)`` for a GET under /api/."""
        if path == "/api/state":
            snap = self.reader.snapshot()
            fresh = {}
            for a in self.addons:
                snap.update(a.state() or {})
                if a.tab:
                    try:
                        fresh[a.tab] = a.fresh() or []
                    except Exception:  # noqa: BLE001 - the strip is only a hint
                        fresh[a.tab] = []
            snap["fresh"] = fresh
            snap.update(now=time.time(), version=__version__,
                        update=self.updates.state() if self.updates else None)
            return _json(snap)
        for a in self.addons:
            out = a.handle_get(path, query)
            if out is not None:
                return out
        return _json({"ok": False, "why": "not found"}, 404)

    def post(self, path: str, body: dict):
        if path == "/api/key" and self.reader.api:
            try:
                self.reader.api.set_key(str(body.get("key") or "")[:200])
                return _json({"ok": True})
            except OSError as e:
                return _json({"ok": False, "why": str(e)})
        if path == "/api/market/list":
            self.reader.set_market_list([str(x) for x in body.get("names") or []])
            return _json({"ok": True})
        return _json({"ok": False, "why": "not found"}, 404)
