"""Read solo dungeon data from the game window."""
from __future__ import annotations

import json
import time

from . import cdp as cdplib

READ_EXPR = r"""(async()=>{
  let app=null; const root=document.querySelector('#q-app');
  if(root&&root.__vue_app__) app=root.__vue_app__;
  if(!app){for(const n of document.querySelectorAll('body *')){if(n.__vue_app__){app=n.__vue_app__;break}}}
  if(!app) return {ok:false,why:'no_app'};
  const pinia=app.config.globalProperties.$pinia; if(!pinia) return {ok:false,why:'no_pinia'};
  const s=pinia.state.value, D=s.DungeonStore||{};
  let sys=null, uid=null, credits=null;
  for(const k in s){const v=s[k]||{};
    if(!sys&&v.currentSystem&&v.currentSystem._id) sys=v.currentSystem;
    if(!uid&&typeof v.uid==='string') uid=v.uid;}
  if(s.CurrencyStore&&typeof s.CurrencyStore.credits==='number') credits=s.CurrencyStore.credits;
  const ly=(x1,y1,x2,y2)=>Math.sqrt((Math.abs(x1-x2)*10)**2+(Math.abs(y1-y2)*10)**2);
  let stations=[];
  for(const k in s){const v=s[k]||{}; if(Array.isArray(v.spaceStations)&&v.spaceStations.length){stations=v.spaceStations;break}}
  stations=stations.filter(t=>t&&t.system_parked).map(t=>({name:t.name||null,x:t.system_parked.coordinate_x,y:t.system_parked.coordinate_y}));
  const strip=d=>{const o=JSON.parse(JSON.stringify(d));
    const sx=o.system&&o.system.coordinate_x, sy=o.system&&o.system.coordinate_y;
    if(typeof sx==='number'&&typeof sy==='number'){
      if(sys&&typeof sys.coordinate_x==='number') o.dist_here=ly(sx,sy,sys.coordinate_x,sys.coordinate_y);
      let best=null; for(const t of stations){const dd=ly(sx,sy,t.x,t.y); if(!best||dd<best.d) best={d:dd,name:t.name};}
      if(best){o.dist_station=best.d; o.station_name=best.name;}}
    o.in_current_system=!!(sys&&o.system&&o.system._id===sys._id);
    o.voyager_access=!!(uid&&o.voyager_discovered_by===uid);
    o.already_ran=!!(uid&&Array.isArray(o.runners)&&o.runners.includes(uid));
    delete o.voyager_discovered_by; delete o.runners; return o;};
  const errors=[], shared=%(shared)s, seen=%(seen)s, logs=%(logs)s;
  const dungeons=seen?seen.map(strip):shared?shared.map(d=>strip(Object.assign({},d,{runners:[],voyager_discovered_by:null}))):[];
  if(!seen&&!shared) errors.push('No entrance list yet. Open Dungeons > Solo in the game.');
  const st=D.soloPlayerStats?JSON.parse(JSON.stringify(D.soloPlayerStats)):null;
  const setupAll=D.setup?JSON.parse(JSON.stringify(D.setup)):{};
  const setup=setupAll.powerups||{};
  const C=s.CurrencyStore||{}, wallet={};
  for(const k of ['credits','cosmic_dust','quantum_cores']) if(typeof C[k]==='number') wallet[k]=C[k];
  const want=%(mats)s;
  for(const m of ((s.MaterialsStore||{}).materialsList||[])){const n=m&&m.item&&m.item.name;
    if(n&&want.includes(n)) wallet[n]=m.quantity;}
  for(const n of want) if(!(n in wallet)&&(s.MaterialsStore||{}).materialsList) wallet[n]=0;
  return {ok:true,stats:st,daily_runs:typeof D.soloDailyRuns==='number'?D.soloDailyRuns:null,
          relics:typeof D.soloRelics==='number'?D.soloRelics:null,powerups:setup,credits,setup:setupAll,wallet,
          current_system:sys?{name:sys.name||null,x:sys.coordinate_x,y:sys.coordinate_y}:null,
          dungeons,logs,errors,now:Date.now()/1000};
})()"""


def mark_ran_from_logs(data: dict) -> None:
    """Mark shared entrances you ran, found in your own logs."""
    logs = data.get("logs") or []
    for d in data.get("dungeons") or []:
        if d.get("already_ran"):
            continue
        key = (d.get("reward_modifier"), d.get("difficulty_modifier"), d.get("boss_weakness"))
        lo, hi = d.get("spawnAt") or 0, d.get("closesAt") or float("inf")
        if any((l.get("reward_modifier"), l.get("difficulty_modifier"), l.get("boss_weakness")) == key
               and lo <= (l.get("completedAt") or 0) <= hi for l in logs):
            d["already_ran"] = True


def log_rows(d) -> list:
    if isinstance(d, list):
        return d
    d = d if isinstance(d, dict) else {}
    return d.get("logs") or d.get("rows") or d.get("results") or d.get("data") or []


def seen_logs(capture) -> list:
    out = {}
    for _, _, d in reversed(capture.find("/api/dungeons/solodungeonlogs", exact=True) if capture else []):
        for row in log_rows(d):
            if isinstance(row, dict):
                out[row.get("_id") or id(row)] = row
    return sorted(out.values(), key=lambda r: r.get("completedAt") or 0, reverse=True)


def read_game(port: int | None = None, user_data: str | None = None, capture=None,
              shared: list | None = None, shared_at: float | None = None, api=None) -> dict:
    """Your stats from the game window, with the newest entrance list: seen in the game, the API or shared."""
    at, seen = capture.get("/api/dungeons/solodungeons") if capture else (None, None)
    seen = seen.get("dungeons") if isinstance(seen, dict) else None
    api_at, api_list = api.get("/public/solodungeons") if api else (None, None)
    api_list = api_list.get("dungeons") if isinstance(api_list, dict) else api_list
    if isinstance(api_list, list) and api_list and (api_at or 0) > (shared_at or 0):
        shared, shared_at = api_list, api_at
    if seen and shared and (shared_at or 0) > at:
        seen = None
    p = cdplib.find_port(user_data, port)
    if not p:
        raise cdplib.CDPError("Stellar Odyssey is not running (no DevTools port found)")
    target = cdplib.pick_game_target(cdplib.page_targets(p))
    if not target:
        raise cdplib.CDPError("The game window was not found")
    s = cdplib.Session(target["webSocketDebuggerUrl"])
    try:
        from .upgrades import RADIATION_COSTS
        mats = sorted({r for c in RADIATION_COSTS.values() for r in c} - {"credits", "cosmic_dust"})
        expr = READ_EXPR % {"mats": json.dumps(mats), "logs": json.dumps(seen_logs(capture)),
                            "seen": json.dumps(seen) if seen else "null",
                            "shared": json.dumps(shared) if shared else "null"}
        data = s.evaluate(expr, timeout=20.0)
    finally:
        s.close()
    if not isinstance(data, dict) or not data.get("ok"):
        raise cdplib.CDPError(f"Could not read the game: {data!r}")
    data["seen_at"] = at if seen else None
    if not seen and shared:
        mark_ran_from_logs(data)
    return data


# -- the official API (any client: Steam app or browser)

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
    stats = pick("soloPlayerStats", "playerStats", "stats")
    if isinstance(stats, dict) and stats:
        out["stats"] = stats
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
    """The Dungeons tab's read from the API alone: entrances, where you are, stations and wallet."""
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
            "now": time.time(), "api_at": at, "user_at": u_at, "seen_at": None}
    data.update(solo_from_user(user))
    return data
