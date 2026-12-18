"""Map tab: the galaxy with the Starter systems, Space Stations, their range and the Squad Dungeon entrances.

Everything comes from the official game API:
  * /public/user      your squadron's Space Stations (with their Range level) and where your ship is;
  * /public/stations  every squadron's Space Stations (name, squadron and position);
  * /public/dungeons  this week's Squad Dungeon entrances;
  * /public/systems   every discovered system, for the Full galaxy layer (see galaxy.py).
The Starter systems and the galaxy size are fixed game constants (Steam realm).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from stellar_dashboard.addons import Addon

PANEL = Path(__file__).resolve().with_name("map_panel.html")

STATIONS_EVERY = 6 * 3600       # seconds between /public/stations reads
DUNGEONS_EVERY = 6 * 3600       # entrances move once a week

MIN_COORD, MAX_COORD = 1, 7000
LY_PER_UNIT = 10
STATION_BASE_RANGE = 100        # ly
STATION_RANGE_STEP = 10         # ly per Range level
STARTERS = [  # name, star, x, y
    ("Aldebaran", "K type", 875, 6125), ("Sirius", "A type", 875, 3500), ("Therion", "Black Hole", 875, 875),
    ("Nyxar", "O type", 3500, 6125), ("Sun", "G type", 3500, 3500), ("Vega", "A type", 3500, 875),
    ("Antares", "M type", 6125, 6125), ("Rigel", "B type", 6125, 3500), ("Polaris", "F type", 6125, 875),
]
DUNGEON_NAMES = {"battling": "Obsidian Bastion", "gathering": "Ivory Caves", "crafting": "Iron Graveyard",
                 "exploring": "Onyx Horizon", "special": "Stellar Ruins"}
STATION_LEVELS = ("range", "portal", "exploring", "astronomy")


def ly(x1, y1, x2, y2) -> float:
    """Distance in light years, as the game works it out (10 ly per map unit)."""
    return math.hypot((x1 - x2) * LY_PER_UNIT, (y1 - y2) * LY_PER_UNIT)


def station_range(level) -> int:
    return STATION_BASE_RANGE + int(level or 0) * STATION_RANGE_STEP


def nearest_starter(x, y) -> dict:
    best = min(STARTERS, key=lambda s: ly(x, y, s[2], s[3]))
    return {"name": best[0], "dist": ly(x, y, best[2], best[3])}


def nearest_station(x, y, stations: list[dict]) -> dict | None:
    """The closest station whose range covers (x, y), else the one that falls shortest."""
    best = None
    for s in stations:
        d = ly(x, y, s["x"], s["y"])
        row = {"name": s.get("name"), "dist": d, "range": s["range_ly"], "ok": d <= s["range_ly"]}
        key = (not row["ok"], d if row["ok"] else d - row["range"])
        if best is None or key < best[0]:
            best = (key, row)
    return best[1] if best else None


def own_stations(user: dict | None) -> list[dict]:
    out = []
    for s in (user or {}).get("squadronSpaceStations") or []:
        sy = s.get("system") or {}
        if not isinstance(sy, dict) or sy.get("coordinate_x") is None:
            continue
        row = {k: s.get(k) or 0 for k in STATION_LEVELS}
        row.update(name=s.get("name"), system=sy.get("name"), x=sy["coordinate_x"], y=sy["coordinate_y"],
                   range_ly=station_range(s.get("range")))
        out.append(row)
    return out


def other_stations(body, squadron: str | None) -> list[dict] | None:
    rows = body.get("stations") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        return None
    return [{"name": r.get("name"), "squadron": r.get("squadron"), "x": r["x"], "y": r["y"]}
            for r in rows if isinstance(r, dict) and r.get("x") is not None and r.get("y") is not None
            and not (squadron and r.get("squadron") == squadron)]


def entrances(body, stations: list[dict], now: float) -> list[dict] | None:
    rows = body.get("dungeons") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        return None
    order = list(DUNGEON_NAMES)
    out = []
    for e in rows:
        s = (e or {}).get("system") or {}
        x, y = s.get("coordinate_x"), s.get("coordinate_y")
        if x is None or y is None:
            continue
        reset = e.get("resetsAt")
        out.append({"type": e.get("type"), "name": DUNGEON_NAMES.get(e.get("type"), e.get("name")),
                    "system": s.get("name"), "star": s.get("star"), "x": x, "y": y,
                    "resets_in": reset - now if isinstance(reset, (int, float)) else None,
                    "station": nearest_station(x, y, stations), "starter": nearest_starter(x, y)})
    out.sort(key=lambda r: order.index(r["type"]) if r["type"] in order else 99)
    return out


def build(user: dict | None, stations_body, dungeons_body, now: float | None = None) -> dict:
    now = now or time.time()
    sq = (user or {}).get("squadron")
    squadron = sq.get("name") if isinstance(sq, dict) else None
    mine = own_stations(user)
    ship = (user or {}).get("currentSystem")
    if isinstance(ship, dict) and ship.get("coordinate_x") is not None:
        x, y = ship["coordinate_x"], ship["coordinate_y"]
        ship = {"name": ship.get("name"), "x": x, "y": y, "starter_here": bool(ship.get("starter")),
                "station": nearest_station(x, y, mine), "starter": nearest_starter(x, y)}
    else:
        ship = None
    ents = entrances(dungeons_body, mine, now)
    others = other_stations(stations_body, squadron)
    return {"ok": True, "bounds": [MIN_COORD, MAX_COORD], "ly_per_unit": LY_PER_UNIT,
            "starters": [{"name": n, "star": st, "x": x, "y": y} for n, st, x, y in STARTERS],
            "squadron": squadron, "user_known": bool(user), "stations": mine,
            "others": others or [], "others_known": others is not None,
            "others_squadrons": len({o["squadron"] for o in others or []}),
            "entrances": ents or [], "entrances_known": ents is not None, "ship": ship}


class MapAddon(Addon):
    name = "map"
    tab = "map"

    def fresh(self):
        return [{"label": "Account", "route": "/public/user"}, {"label": "Stations", "route": "/public/stations"},
                {"label": "Squad Dungeons", "route": "/public/dungeons"}]

    def __init__(self):
        self.reader = None
        self.galaxy = None

    def _api(self):
        return getattr(self.reader, "api", None)

    def _want(self):
        api = self._api()
        if api:
            api.want("/public/stations", STATIONS_EVERY)
            api.want("/public/dungeons", DUNGEONS_EVERY)
        return api

    def start(self, ctx):
        from .galaxy import Galaxy
        self.reader = ctx.reader
        self.galaxy = Galaxy(Path(ctx.data_home) / "map", self._api,
                             shared=not getattr(ctx.args, "no_shared_data", False))
        try:
            self._want()
        except Exception:  # noqa: BLE001 - the tab still opens and asks again
            pass

    def handle_get(self, path, query):
        if path == "/api/map/galaxy":
            self.galaxy.wanted()
            body = dict(self.galaxy.body(), status=self.galaxy.status())
        elif path != "/api/map":
            return None
        else:
            api = self._want()
            if not api:
                body = {"ok": False, "why": "No game API. Press API and add your key."}
            else:
                user_at, user = api.user()
                st_at, st = api.get("/public/stations")
                dg_at, dg = api.get("/public/dungeons")
                try:
                    body = build(user, st, dg)
                    body["at"] = {"user": user_at, "stations": st_at, "dungeons": dg_at}
                except Exception as exc:  # noqa: BLE001 - shown on the page
                    body = {"ok": False, "why": f"Could not build the map: {exc}"}
            if self.galaxy:
                body["galaxy"] = self.galaxy.status()
        return json.dumps(body, separators=(",", ":"), default=str).encode(), "application/json", 200

    def page(self):
        return PANEL.read_text(encoding="utf-8")
