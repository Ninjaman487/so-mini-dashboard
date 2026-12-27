"""Dungeons tab, from the game API."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from stellar_dashboard import tasks
from stellar_dashboard.addons import Addon

HERE = Path(__file__).resolve()

PANEL = HERE.with_name("dungeons_panel.html")
CACHE_SECONDS = 3600
RETRY_SECONDS = 60
SHARED_MAX_AGE = 1.25 * 3600


def _json(obj, code=200):
    return json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json", code


def keep_stats(data: dict, old: dict | None):
    """Solo stats for a read: the game's own when the API gives them, else the ones worked out from your
    account (``stats_api``), else the last ones a read had, with when they were read."""
    from .solo_stats import complete
    computed = data.pop("stats_api", None)
    if data.get("stats"):
        data["stats_at"] = data.get("user_at") or data.get("now") or time.time()
    elif complete(computed):
        data.update(stats=computed, stats_computed=True, stats_at=data.get("user_at") or data.get("now") or time.time())
    elif old and old.get("stats"):
        data.update(stats=old["stats"], stats_computed=old.get("stats_computed", False),
                    stats_at=old.get("stats_at") or old.get("now"))
    # The Dungeon Reward Boost comes with every /user read, so it is never left behind with old stats.
    boost = data.get("reward_boost")
    if boost is None and old:
        boost = old.get("reward_boost")
    if boost is not None:
        data["reward_boost"] = boost
        if isinstance(data.get("stats"), dict):
            data["stats"] = {**data["stats"], "reward_boost": boost}


class DungeonsAddon(Addon):
    name = "dungeons"
    tab = "dungeons"

    def fresh(self):
        d = self.data or {}
        items = [{"label": "Account", "route": "/public/user", "max_age": 3 * 3600},
                 {"label": "Solo Dungeons", "route": "/public/solodungeons", "max_age": 3 * 3600}]
        if d.get("stats_at") and d.get("stats_at") != d.get("user_at"):
            items.append({"label": "Solo stats", "at": d.get("stats_at"), "max_age": 6 * 3600})
        return items

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.error = None
        self.at = 0.0
        self.args = None
        self.busy = False
        self.tried = 0.0
        self.saved = None
        self.reader = None
        self.ledger = None

    def add_arguments(self, ap):
        ap.add_argument("--no-shared-data", action="store_true",
                        help="Do not download the shared dungeon entrance and squadron lists")

    def start(self, ctx):
        self.args = ctx.args
        self.reader = ctx.reader
        self.saved = Path(ctx.data_home) / "dungeons" / "last_read.json"
        from .tracker import Ledger
        self.ledger = Ledger(Path(ctx.data_home) / "dungeons" / "relic_ledger.json")
        from .shared import SharedFeed
        self.feed = SharedFeed("dungeons.json", "dungeons", Path(ctx.data_home) / "dungeons",
                               enabled=not getattr(ctx.args, "no_shared_data", False))
        try:
            self.data = json.loads(self.saved.read_text(encoding="utf-8"))
            if self.data.get("source") != "api":
                raise ValueError("not a game API read")    # saved by an older version
            self.at = float(self.data.get("now") or self.saved.stat().st_mtime)
        except (OSError, ValueError, TypeError, AttributeError):
            self.data = None

    def _read(self) -> dict:
        """Entrances, ran flags, location, stations, wallet, Dungeon Setup and solo stats, from the game API."""
        from .reader import read_api
        from .upgrades import RADIATION_COSTS
        api = getattr(self.reader, "api", None)
        if not api or not getattr(api, "key", None):
            raise RuntimeError("Add your game API key under API to see Dungeons.")
        if not (api.get("/public/solodungeons")[0] or api.user()[0]):
            raise RuntimeError("Waiting for the first game API read.")
        mats = sorted({x for c in RADIATION_COSTS.values() for x in c} - {"credits", "cosmic_dust"})
        doc = self.feed.fresh(SHARED_MAX_AGE)
        return read_api(api, known=(self.data or {}).get("dungeons") or (doc or {}).get("dungeons"), mats=mats)

    def _update(self):
        try:
            data = self._read()
            keep_stats(data, self.data)
            with self.lock:
                self.data, self.error, self.at = data, None, float(data.get("now") or time.time())
                if self.ledger:
                    self.ledger.note(data.get("user_at"), data.get("solo_counters"), data.get("dungeons"),
                                     data.get("api_at"))
            try:
                self.saved.parent.mkdir(parents=True, exist_ok=True)
                self.saved.write_text(json.dumps(data, default=str), encoding="utf-8")
            except OSError:
                pass
        except Exception as exc:  # noqa: BLE001 - shown on the page
            with self.lock:
                self.error = str(exc)
        finally:
            with self.lock:
                self.busy = False

    def _kick(self, force):
        """Start a read if due. Call with the lock held."""
        now = time.time()
        api = getattr(self.reader, "api", None)
        newer = bool(api and max(api.get("/public/solodungeons")[0] or 0, api.user()[0] or 0) > max(self.at, self.tried))
        if not self.busy and (force or newer or (now - self.at > CACHE_SECONDS and now - self.tried > RETRY_SECONDS)):
            self.busy, self.tried = True, now
            tasks.later(self._update, name="dungeons-read")

    def handle_get(self, path, query):
        if path != "/api/dungeons":
            return None
        from .view import build

        def limit(key):
            try:
                v = float(query.get(key) or "")
                return v if v >= 0 else None
            except ValueError:
                return None
        try:
            typed, typed_at = int(query.get("start") or 0), float(query.get("start_at") or 0)
        except ValueError:
            typed, typed_at = 0, 0.0
        typed = typed if 1 <= typed <= 999 else None
        with self.lock:
            self._kick(query.get("refresh") == "1")
            data, error, busy = self.data, self.error, self.busy
            runs_today = self.ledger.runs_today() if self.ledger else None
            recent = self.ledger.recent_clears() if self.ledger else []
            ran_since, maybe_since = self.ledger.runs_after(typed_at) if self.ledger and typed and typed_at else (0, 0)
        if data is None:
            return _json({"ok": False, "updating": busy,
                          "why": "Reading the game API…" if busy else (error or "No data yet.")})
        if data.get("daily_runs") is None and runs_today is not None:
            data = {**data, "daily_runs": runs_today}     # counted from the run counter's readings
        stats = data.get("stats")
        if recent and isinstance(stats, dict) and not stats.get("recent_clears"):
            # The API has no recent clears, which set the start level: use the ones worked out from relics.
            data = {**data, "stats": {**stats, "recent_clears": recent}}
        try:
            v = build(data, max_here=limit("max_here"), max_station=limit("max_station"),
                      chosen=[c for c in (query.get("pick") or "").split(",") if c], by=query.get("by"),
                      start_level=None if ran_since else typed, using=query.get("powerup"))
        except Exception as exc:  # noqa: BLE001 - shown on the page
            return _json({"ok": False, "updating": busy, "why": f"Could not plan: {exc}"})
        v["updating"] = busy
        # A run changes your start level, so one typed before it is dropped, not kept.
        v["start_expired"], v["start_check"] = bool(ran_since), bool(maybe_since and not ran_since)
        if self.ledger:
            with self.lock:
                self.ledger.predict(v.get("entrances") or [], data.get("now"))
                v["tracker"] = self.ledger.summary()
        if error and not busy:
            v["errors"] = [f"Last update failed, showing the saved read: {error}"] + list(v.get("errors") or [])
        return _json(v)

    def page(self):
        return PANEL.read_text(encoding="utf-8")


def main(argv=None):
    from stellar_dashboard.server import main as dashboard_main
    return dashboard_main(argv)


if __name__ == "__main__":
    main()
