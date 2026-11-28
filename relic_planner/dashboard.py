"""Dungeons tab for the dashboard, as a built-in add-on. Read-only.

Shows today's solo dungeon picks, every open entrance, the upgrade what-if, a relic tracker
and a replay player for your recent runs. The tab opens at once with the last read and the
game is read again in the background at most once an hour. The entrance list comes from the
shared copy (shared.py) while it is at most 75 minutes old; otherwise, and on Refresh, it is
read from the game server too. Which entrances you have Voyager access to is only in the live
list, so it is remembered from the last live read.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from stellar_dashboard.addons import Addon

HERE = Path(__file__).resolve()

PANEL = HERE.with_name("dungeons_panel.html")
CACHE_SECONDS = 3600            # read your game at most once an hour
RETRY_SECONDS = 60              # after a failed read
SHARED_MAX_AGE = 1.25 * 3600    # use the shared entrance list while it is at most this old


def _json(obj, code=200):
    return json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json", code


class DungeonsAddon(Addon):
    name = "dungeons"

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.predictions = None
        self.error = None
        self.at = 0.0
        self.args = None
        self.busy = False        # a background game read is running
        self.tried = 0.0         # last read attempt, so a failing read is not retried on every request
        self.saved = None        # last read, kept so the tab opens at once with it
        self.recorded = None     # the read predictions were last recorded for

    def add_arguments(self, ap):
        ap.add_argument("--dungeon-log-pages", type=int, default=2,
                        help="Pages of 50 solo dungeon logs to read for the Dungeons tab")
        ap.add_argument("--no-shared-data", action="store_true",
                        help="Always read dungeon entrances and squadrons from the game server, not the shared copy")
        ap.add_argument("--import-replays", metavar="FILE",
                        help="Add replays saved with --save-replays to the replay player")

    def start(self, ctx):
        from .tracker import PredictionLog
        self.args = ctx.args
        self.reader = ctx.reader
        self.predictions = PredictionLog(Path(ctx.data_home) / "dungeons" / "predictions.jsonl")
        from .replay_view import ReplayCache
        self.replays = ReplayCache(Path(ctx.data_home) / "dungeons" / "replays")
        self.saved = Path(ctx.data_home) / "dungeons" / "last_read.json"
        from .shared import SharedFeed
        self.feed = SharedFeed("dungeons.json", "dungeons", Path(ctx.data_home) / "dungeons",
                               enabled=not getattr(ctx.args, "no_shared_data", False))
        try:
            self.data = json.loads(self.saved.read_text(encoding="utf-8"))
            self.at = float(self.data.get("now") or self.saved.stat().st_mtime)
            self.recorded = self.data.get("now")      # already recorded when it was read
        except (OSError, ValueError, TypeError, AttributeError):
            self.data = None
        files = [Path(ctx.args.import_replays)] if getattr(ctx.args, "import_replays", None) else []
        for f in files:
            try:
                n = self.replays.add_raw(json.loads(f.read_text(encoding="utf-8")))
                if n:
                    print(f"Dungeons: {n} replays from {f.name}")
            except Exception as exc:  # noqa: BLE001 - a bad file should not stop the dashboard
                print(f"Dungeons: skipped {f.name} ({exc})")

    def _voyager(self, data: dict, live: bool):
        """Remember Voyager access from live reads; apply it to reads from the shared list."""
        f = Path(self.saved).with_name("voyager_access.json")
        try:
            known = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        now = data.get("now") or time.time()
        known = {k: v for k, v in known.items() if isinstance(v, (int, float)) and v > now}
        for d in data.get("dungeons") or []:
            if live and d.get("voyager_access") and d.get("_id"):
                known[d["_id"]] = d.get("closesAt") or now + 86400
            elif not live and d.get("_id") in known:
                d["voyager_access"] = True
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(known), encoding="utf-8")
        except OSError:
            pass

    def _read(self, live: bool = False) -> dict:
        from .reader import read_game
        r = self.reader
        doc = None if live else self.feed.fresh(SHARED_MAX_AGE)
        data = read_game(getattr(r, "port", None) or getattr(r, "port_arg", None), getattr(r, "user_data", None),
                         log_pages=getattr(self.args, "dungeon_log_pages", 2),
                         shared=doc["dungeons"] if doc else None)
        data["shared_at"] = doc["generated_at"] if doc else None
        self._voyager(data, live=doc is None)
        return data

    def _update(self, live: bool = False):
        try:
            data = self._read(live)
            with self.lock:
                self.data, self.error, self.at = data, None, float(data.get("now") or time.time())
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
        """Start a background game read if one is due. Call with the lock held."""
        now = time.time()
        newer = (self.data is not None and now - self.at > RETRY_SECONDS
                 and self.feed.newer_than(self.data.get("shared_at") or 0, SHARED_MAX_AGE, now))
        if not self.busy and (force or newer or (now - self.at > CACHE_SECONDS and now - self.tried > RETRY_SECONDS)):
            self.busy, self.tried = True, now
            threading.Thread(target=self._update, args=(bool(force),), daemon=True, name="dungeons-read").start()

    def _replays(self, path, query):
        from .replay_view import fetch_replay, run_list
        if path == "/api/dungeons/replays":
            runs = {r["id"]: r for r in self.replays.known()}
            runs.update({r["id"]: r for r in run_list((self.data or {}).get("logs") or [])})
            have = {r["id"] for r in self.replays.known()}
            out = sorted(runs.values(), key=lambda r: r.get("completed_at") or 0, reverse=True)
            return _json({"ok": True, "runs": [dict(r, saved=r["id"] in have) for r in out]})
        r = self.reader
        try:
            return _json({"ok": True, "replay": self.replays.get(
                query.get("id") or "",
                lambda i: fetch_replay(i, getattr(r, "port", None) or getattr(r, "port_arg", None),
                                       getattr(r, "user_data", None)))})
        except Exception as exc:  # noqa: BLE001 - shown on the page
            return _json({"ok": False, "why": f"Could not load the replay: {exc}"})

    def handle_get(self, path, query):
        if path in ("/api/dungeons/replays", "/api/dungeons/replay"):
            return self._replays(path, query)
        if path != "/api/dungeons":
            return None
        from .view import build

        def limit(key):
            try:
                v = float(query.get(key) or "")
                return v if v >= 0 else None
            except ValueError:
                return None
        # Answers at once with the last read (saved across restarts) and reads the game again in
        # the background when that read is over a minute old, or when Refresh is pressed.
        with self.lock:
            self._kick(query.get("refresh") == "1")
            data, error, busy = self.data, self.error, self.busy
        if data is None:
            return _json({"ok": False, "updating": busy,
                          "why": "Reading the game…" if busy else (error or "No data yet.")})
        try:
            v = build(data, max_here=limit("max_here"), max_station=limit("max_station"),
                      predictions=self.predictions.load(),
                      chosen=[c for c in (query.get("pick") or "").split(",") if c])
            if v.get("ok") and self.recorded != data.get("now"):
                self.recorded = data.get("now")
                self.predictions.record([r for r in v["entrances"] if r["usable"]], v["start_level"],
                                        data.get("now"))
        except Exception as exc:  # noqa: BLE001 - shown on the page
            return _json({"ok": False, "updating": busy, "why": f"Could not plan: {exc}"})
        v["updating"] = busy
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
