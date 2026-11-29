"""Read solo dungeon data from the game window."""
from __future__ import annotations

import json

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
