"""Read solo dungeon data from the game API (any client: Steam app or browser)."""
from __future__ import annotations

import json
import time


def _ly(x1, y1, x2, y2) -> float:
    """Same distance as the game's Dungeons page: 10 light-years per map unit, x and y only."""
    return ((abs(x1 - x2) * 10) ** 2 + (abs(y1 - y2) * 10) ** 2) ** 0.5


def _location(user: dict, dungeons: list) -> tuple | None:
    sys = (user or {}).get("currentSystem") or {}
    if isinstance(sys.get("coordinate_x"), (int, float)) and isinstance(sys.get("coordinate_y"), (int, float)):
        return sys.get("name"), sys["coordinate_x"], sys["coordinate_y"]
    for d in dungeons:
        try:
            x, y = json.loads(d.get("playerLocation") or "null")[:2]
            return None, float(x), float(y)
        except (TypeError, ValueError):
            continue
    return None


def _first(d: dict, *names):
    for n in names:
        if isinstance(d, dict) and d.get(n) is not None:
            return d[n]
    return None


def solo_from_user(user: dict) -> dict:
    """Solo dungeon stats, runs today, relics and setup from /user ``dungeons``, where the API has them."""
    dn = (user or {}).get("dungeons") or {}
    solo = _first(dn, "solo", "soloDungeons") or {}
    pick = lambda *n: _first(dn, *n) if _first(dn, *n) is not None else _first(solo, *n)
    out = {}
    from .solo_stats import reward_boost
    boost = reward_boost(user)
    if boost is not None:
        out["reward_boost"] = boost
    stats = pick("soloPlayerStats", "playerStats", "stats")
    if isinstance(stats, dict) and stats:
        from .solo_stats import use_run_gather
        out["stats"] = dict(stats)
        use_run_gather(out["stats"], user)
    else:
        from .solo_stats import solo_stats_from_user
        computed = solo_stats_from_user(user)
        if computed:
            out["stats_api"] = computed
    runs = pick("soloDailyRuns", "dailyRuns", "daily_runs")
    if isinstance(runs, (int, float)):
        out["daily_runs"] = runs
    relics = pick("soloRelics", "relics")
    if isinstance(relics, (int, float)):
        out["relics"] = relics
    setup = pick("setup")
    if not isinstance(setup, dict) and any(isinstance(dn.get(a), dict) for a in ("battling", "gathering", "crafting", "exploring")):
        setup = dn      # /user ``dungeons`` is the Dungeon Setup itself: boost, tier, radiation and power per activity
    if isinstance(setup, dict):
        out["setup"] = setup
        out["powerups"] = setup.get("powerups") or {}
    return out


def steps_from_rooms(rooms) -> list:
    """The game's room list for an API entrance. The pre-boss room, where an equipped Power-Up
    triggers, is added before the boss when the API leaves it out."""
    rooms = sorted((r for r in rooms or [] if isinstance(r, dict) and r.get("type")), key=lambda r: r.get("order") or 0)
    types = [r["type"] for r in rooms]
    if "boss" in types and "prefight" not in types:
        types.insert(types.index("boss"), "prefight")
    return [{"step": i, "type": t} for i, t in enumerate(types)]


def entrance_id(d: dict) -> str:
    s = d.get("system") or {}
    return "api:{}:{}:{}".format(s.get("name"), s.get("coordinate_x"), d.get("spawnAt"))


def read_api(api, known: list | None = None, mats: list | None = None) -> dict:
    """The Dungeons tab's read from the game API: entrances, where you are, stations and wallet."""
    at, body = api.get("/public/solodungeons")
    rows = body.get("dungeons") if isinstance(body, dict) else None
    u_at, user = api.user()
    if not isinstance(rows, list) and not user:
        raise RuntimeError("No game API data yet")
    rows = [dict(d) for d in rows or [] if isinstance(d, dict)]
    user = user or {}
    loc = _location(user, rows)
    stations = []
    for t in user.get("squadronSpaceStations") or []:
        s = (t or {}).get("system") or {}
        if isinstance(s.get("coordinate_x"), (int, float)) and isinstance(s.get("coordinate_y"), (int, float)):
            stations.append((t.get("name"), s["coordinate_x"], s["coordinate_y"]))
    ids = {}
    for k in known or []:
        s = k.get("system") or {}
        if k.get("_id"):
            ids[(s.get("name"), k.get("spawnAt"))] = k
    for d in rows:
        s = d.get("system") or {}
        match = ids.get((s.get("name"), d.get("spawnAt"))) or {}
        d["_id"] = match.get("_id") or entrance_id(d)
        rooms = d.pop("rooms", None)
        if not d.get("steps"):
            d["steps"] = steps_from_rooms(rooms) if rooms else (match.get("steps") or [])
        d["already_ran"] = bool(d.pop("alreadyRan", False))
        sx, sy = s.get("coordinate_x"), s.get("coordinate_y")
        if isinstance(sx, (int, float)) and isinstance(sy, (int, float)):
            if loc:
                d["dist_here"] = _ly(sx, sy, loc[1], loc[2])
                d["in_current_system"] = sx == loc[1] and sy == loc[2]
            best = min(((_ly(sx, sy, x, y), n) for n, x, y in stations), default=None)
            if best:
                d["dist_station"], d["station_name"] = best
        d.pop("playerLocation", None)
    wallet = {}
    cur = user.get("currency") or {}
    for k in ("credits", "cosmic_dust", "quantum_cores"):
        if isinstance(cur.get(k), (int, float)):
            wallet[k] = cur[k]
    if user.get("materials") is not None:
        held = {m.get("name"): m.get("quantity") for m in user.get("materials") or [] if isinstance(m, dict)}
        for n in mats or []:
            wallet[n] = held.get(n) or 0
    data = {"ok": True, "source": "api", "dungeons": rows, "logs": [], "errors": [], "wallet": wallet,
            "credits": cur.get("credits") if isinstance(cur.get("credits"), (int, float)) else None,
            "current_system": {"name": loc[0], "x": loc[1], "y": loc[2]} if loc else None,
            "now": time.time(), "api_at": at, "user_at": u_at}
    data.update(solo_from_user(user))
    from .tracker import counters
    data["solo_counters"] = counters(user)
    from .pvp_buffs import from_user as pvp_from_user
    data["pvp"] = pvp_from_user(user, u_at)
    return data
