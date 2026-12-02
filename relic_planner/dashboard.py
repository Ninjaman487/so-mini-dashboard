"""Dungeons tab."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from stellar_dashboard.addons import Addon

HERE = Path(__file__).resolve()

PANEL = HERE.with_name("dungeons_panel.html")
CACHE_SECONDS = 3600
RETRY_SECONDS = 60
SHARED_MAX_AGE = 1.25 * 3600


def _json(obj, code=200):
    return json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json", code


STAT_KEYS = ("stats", "powerups", "setup", "relics")
WINDOW_ONLY = ("stats", "powerups", "setup", "relics", "daily_runs", "logs")


def keep_stats(data: dict, old: dict | None):
    """A read without solo stats from the game window uses the ones worked out from the API,
    or else keeps the last ones seen, with when they were read.

    An API read has no solo logs and may not have today's run count: those come from the last
    window read, the run count only if it was read today (runs reset at midnight UTC).
    An API-only read (``api_only``) takes nothing from window reads: only its own stats, else the last API-only ones.
    """
    from .solo_stats import merge_api_stats
    if data.get("api_only"):
        merge_api_stats(data, None)
        if not data.get("stats") and old and old.get("api_only") and old.get("stats"):
            data.update(stats=old["stats"], stats_source="api", stats_at=old.get("stats_at") or old.get("now"))
        return
    if data.get("stats"):
        data.pop("stats_api", None)
        data["stats_source"] = "window"
        data["stats_at"] = data.get("window_at") or data.get("now") or time.time()
    elif not merge_api_stats(data, old) and old and old.get("stats"):
        data.update({k: old.get(k) for k in STAT_KEYS if data.get(k) is None or k == "stats"})
        data.update({k: old[k] for k in ("stats_source", "stats_filled", "window_stats", "window_stats_at")
                     if old.get(k) is not None})
        data["stats_at"] = old.get("stats_at") or old.get("now")
    if old and data.get("stats_source") == "api":
        data.update({k: old[k] for k in STAT_KEYS if data.get(k) is None and old.get(k) is not None})
    if old and not data.get("logs") and old.get("logs"):
        data["logs"] = old["logs"]
    if old and data.get("daily_runs") is None and old.get("daily_runs") is not None:
        same_day = (old.get("now") or 0) // 86400 == (data.get("now") or time.time()) // 86400
        data["daily_runs"] = old["daily_runs"] if same_day else 0


class DungeonsAddon(Addon):
    name = "dungeons"

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.predictions = None
        self.error = None
        self.at = 0.0
        self.args = None
        self.busy = False
        self.tried = 0.0
        self.saved = None
        self.recorded = None

    def add_arguments(self, ap):
        ap.add_argument("--no-shared-data", action="store_true",
                        help="Do not download the shared dungeon entrance and squadron lists")
        ap.add_argument("--import-replays", metavar="FILE",
                        help="Add replays from a saved file to the replay player")

    @property
    def window(self) -> bool:
        """Whether the game window may be read: only where the reader connects to it."""
        return bool(getattr(self.reader, "CDP", False))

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
            self.recorded = self.data.get("now")
            if self.data.get("stats"):
                self.data.setdefault("stats_at", self.at)
            if not self.window and not self.data.get("api_only"):
                self.data = None          # a saved read that used the game window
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
        """Remember Voyager access seen in game-window reads; apply it to reads without it."""
        f = Path(self.saved).with_name("voyager_access.json")
        try:
            known = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        now = data.get("now") or time.time()
        known = {k: v for k, v in known.items() if isinstance(v, (int, float)) and v > now}
        for d in data.get("dungeons") or []:
            if d.get("voyager_access") and d.get("_id"):
                known[d["_id"]] = d.get("closesAt") or now + 86400
            elif not live and d.get("_id") in known:
                d["voyager_access"] = True
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(known), encoding="utf-8")
        except OSError:
            pass

    def _read_api_only(self) -> dict:
        """The Dungeons tab from the game API alone: entrances, ran flags, location, stations, wallet,
        Dungeon Setup and solo stats worked out from your account. Runs today, relics held and logs are unknown."""
        from .reader import read_api
        from .upgrades import RADIATION_COSTS
        api = getattr(self.reader, "api", None)
        if not api or not getattr(api, "key", None):
            raise RuntimeError("Add your game API key under API to see Dungeons.")
        if not (api.get("/public/solodungeons")[0] or api.user()[0]):
            raise RuntimeError("Waiting for the first game API read.")
        mats = sorted({x for c in RADIATION_COSTS.values() for x in c} - {"credits", "cosmic_dust"})
        doc = self.feed.fresh(SHARED_MAX_AGE)
        data = read_api(api, known=(self.data or {}).get("dungeons") or (doc or {}).get("dungeons"), mats=mats)
        data["api_only"] = True
        data["shared_at"] = None
        return data

    def _read(self, live: bool = False) -> dict:
        if not self.window:
            return self._read_api_only()
        from .reader import read_game
        from .replay_view import seen_replays
        r = self.reader
        cap = getattr(r, "capture", None)
        doc = self.feed.fresh(SHARED_MAX_AGE)
        api = getattr(r, "api", None)
        window = lambda: read_game(getattr(r, "port", None) or getattr(r, "port_arg", None), getattr(r, "user_data", None),
                                   capture=cap, shared=doc["dungeons"] if doc else None,
                                   shared_at=doc["generated_at"] if doc else None, api=api)
        if api and (api.get("/public/solodungeons")[0] or api.user()[0]):
            # The API gives entrances, ran flags, location, stations and wallet; the game window only
            # what the API lacks: solo stats, Dungeon Setup, runs today, relics held and logs.
            from .reader import read_api
            from .upgrades import RADIATION_COSTS
            mats = sorted({x for c in RADIATION_COSTS.values() for x in c} - {"credits", "cosmic_dust"})
            data = read_api(api, known=(self.data or {}).get("dungeons") or (doc or {}).get("dungeons"), mats=mats)
            try:
                w = window()
                for k in WINDOW_ONLY:
                    if w.get(k) is not None:
                        data[k] = w[k]
                data["window_at"] = w.get("now")
                key = lambda d: ((d.get("system") or {}).get("name"), d.get("spawnAt"))
                voy = {key(d) for d in w.get("dungeons") or [] if d.get("voyager_access")}
                for d in data["dungeons"]:
                    d["voyager_access"] = d.get("voyager_access") or key(d) in voy
            except Exception as exc:  # noqa: BLE001 - kept from the last window read
                data["window_why"] = str(exc)
        else:
            data = window()
            data["source"] = "window"
        data["shared_at"] = doc["generated_at"] if doc and not data.get("seen_at") and data.get("source") != "api" else None
        self._voyager(data, live=bool(data.get("seen_at")))
        self.replays.add_raw([{"replay": d} for d in seen_replays(cap)])
        return data

    def _update(self, live: bool = False):
        try:
            data = self._read(live)
            keep_stats(data, self.data)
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
        """Start a read if due. Call with the lock held."""
        now = time.time()
        cap = getattr(self.reader, "capture", None)
        newer = (self.data is not None and now - self.at > RETRY_SECONDS
                 and self.feed.newer_than(self.data.get("shared_at") or 0, SHARED_MAX_AGE, now))
        newer = newer or bool(self.window and cap and cap.newest(("/api/dungeons/",)) > max(self.at, self.tried))
        api = getattr(self.reader, "api", None)
        newer = newer or bool(api and max(api.get("/public/solodungeons")[0] or 0, api.user()[0] or 0)
                              > max(self.at, self.tried))
        if not self.busy and (force or newer or (now - self.at > CACHE_SECONDS and now - self.tried > RETRY_SECONDS)):
            self.busy, self.tried = True, now
            threading.Thread(target=self._update, args=(bool(force),), daemon=True, name="dungeons-read").start()

    def _replays(self, path, query):
        from .replay_view import run_list, seen_replay
        if not self.window:
            return _json({"ok": False, "runs": [], "why": "Replays are not available in this build."})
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
                lambda i: seen_replay(getattr(r, "capture", None), i))})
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
        with self.lock:
            self._kick(query.get("refresh") == "1")
            data, error, busy = self.data, self.error, self.busy
        if data is None:
            return _json({"ok": False, "updating": busy,
                          "why": ("Reading the game…" if self.window else "Reading the game API…") if busy
                                 else (error or "No data yet.")})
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
