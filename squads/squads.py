"""Squad Bonuses tab: the bonuses every squadron gives its members, by source and total. Read-only.

Bonus sources:
  * Space stations: every station a squadron has parked on a system gives its members
    +5% credits and resources and +5% battling and gathering XP, everywhere.
  * Amplifier: +2% credits (battling) and resources (gathering) per level. Blocked in systems
    another squadron claimed.
  * Trainer: +1% battling and gathering XP per level.
  * Barracks: battling boost against NPCs, +5%/level for levels 1-10, +3% for 11-20, +2% after.
    Blocked in systems another squadron claimed.
  * Forge: +3% chance per level of a +50% crafting XP bonus, +3% dungeon crafting power, and
    Craftron 3000 XP x (1 + 3% x level).
  * Headquarters: Battlefield squadron badge pool x (level + 1), plus 1,000 badges per level a day.
  * Squadron dungeons (highest level cleared: +5%/level to 5, +4% to 10, +3% to 20, +2% after):
    Obsidian Bastion battling XP and credits, Ivory Caves gathering XP and resources, Iron
    Graveyard crafting XP and Craftron 3000 XP, Onyx Horizon exploring XP and cosmic dust. They
    keep working in systems another squadron claimed.

Reads, with the same GET requests the game's Squadrons, Atlas and Rankings pages make, from
inside the game window (the game's sign-in is used, nothing is copied out):
  /api/squadrons/all                   the squadron list
  /api/squadrons/allspacestations      every parked station
  /api/rankings/player/squadron<bldg>  building rankings
  /api/player/publicprofile/<leader>   a leader's public profile, only for squadrons the
                                       rankings did not cover (capped)
No socket messages are sent; nothing is bought, upgraded or changed.

Squadron sizes and bonus building levels are the same for every player, so while the shared
copy (shared.py) is at most 30 hours old only your own squadron is read from the game window.
The shared copy holds no player names: per squadron only its member count, parked station
count and bonus building levels.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
PANEL = HERE.with_name("squads_panel.html")
API_BASE = "https://steamgame.stellarodyssey.app"
CACHE_SECONDS = 24 * 3600    # buildings and stations change slowly: read once a day (Refresh reads now)
SHARED_MAX_AGE = 1.25 * 24 * 3600   # use the shared squadron list while it is at most this old
PROFILE_CAP = 60             # most leader profiles fetched in one read

STATION_PCT = 5              # per parked station: credits+resources, battling+gathering XP
AMPLIFIER_PCT = 2            # per level: credits+resources
TRAINER_PCT = 1              # per level: battling+gathering XP
FORGE_PCT = 3                # per level: chance of +50% crafting XP, and dungeon crafting power
BUILDINGS = ("Amplifier", "Trainer", "Barracks", "Forge", "headquarters", "Academy", "Storage")
# Squadron dungeons are not released on Steam yet (the dev expects early 2027). Set to True once they are: the four dungeon
# bonuses then count in the totals, and the tab shows the Squad Dungeons and Craft XP columns.
SQUAD_DUNGEONS = False
DUNGEONS = {"battling": "Obsidian Bastion", "gathering": "Ivory Caves", "crafting": "Iron Graveyard",
            "exploring": "Onyx Horizon"}
RANKED = {"battlingdungeons": "Obsidian Bastion", "gatheringdungeons": "Ivory Caves",
          "craftingdungeons": "Iron Graveyard", "exploringdungeons": "Onyx Horizon",
          "squadronamplifier": "Amplifier", "squadrontrainer": "Trainer", "squadronbarracks": "Barracks",
          "squadronforge": "Forge", "squadronheadquarters": "headquarters"}
SHARED_LEVELS = ("Amplifier", "Trainer", "Barracks", "Forge", "headquarters") + tuple(DUNGEONS.values())


def dungeon_pct(level: int) -> int:
    """Bonus % for a squadron dungeon's highest level cleared."""
    e = int(level or 0)
    return min(e, 5) * 5 + max(0, min(e - 5, 5)) * 4 + max(0, min(e - 10, 10)) * 3 + max(0, e - 20) * 2


def barracks_pct(level: int) -> int:
    """Barracks bonus %: +5/level to 10, +3/level to 20, +2/level after."""
    t = 0
    for n in range(1, int(level or 0) + 1):
        t += 5 if n <= 10 else 3 if n <= 20 else 2
    return t


READ_EXPR = r"""(async()=>{
  const base=%(base)s, errors=[];
  const get=async(path)=>{const r=await fetch(base+path,{credentials:'include',method:'GET'});
    if(!r.ok) throw new Error(path.split('?')[0]+' '+r.status); return r.json();};
  const tryget=async p=>{try{return await get(p)}catch(e){errors.push(String(e.message||e));return null}};
  const nm=v=>v==null?null:typeof v==='string'?v:(v.name||v.username||null);
  const lv=b=>({name:b&&b.name,level:typeof (b&&b.level)==='number'?b.level:null});
  // Your own squadron, from the game's squadron store (name and buildings only).
  let app=null; const root=document.querySelector('#q-app');
  if(root&&root.__vue_app__) app=root.__vue_app__;
  if(!app){for(const n of document.querySelectorAll('body *')){if(n.__vue_app__){app=n.__vue_app__;break}}}
  let own=null;
  if(app&&app.config.globalProperties.$pinia){const s=app.config.globalProperties.$pinia.state.value;
    const Q=s.squadronStore||{};
    // The player's squadron sits on whichever store holds a squadron object; only its name and buildings are read.
    let sq=null; for(const k in s){const v=s[k]; if(v&&v.squadron&&typeof v.squadron==='object'&&v.squadron.name){sq=v.squadron;break}}
    if(sq){const st=(Q.spaceStations||[]);
      const ds=(sq.dungeons&&sq.dungeons.statistics)||{}, dn=%(dungeons)s;
      own={name:sq.name,buildings:(Array.isArray(sq.buildings)?sq.buildings.map(lv):[]).concat(
             Object.keys(dn).filter(k=>ds[k+'Runs']&&typeof ds[k+'Runs'].highest==='number')
               .map(k=>({name:dn[k],level:ds[k+'Runs'].highest}))),
           stations:st.length?st.filter(t=>t&&t.system_parked).length:null};}}
  if(!%(live)s) return {ok:true,own,errors,now:Date.now()/1000};
  const al=await tryget('/api/squadrons/all');
  const list=((al&&(al.squadronList||al.squadrons||al.results))||(Array.isArray(al)?al:[])).map(q=>({
    name:q.name,members:Array.isArray(q.members)?q.members.length:(typeof q.members==='number'?q.members:null),
    max_members:typeof q.maxMembers==='number'?q.maxMembers:null,leader:nm(q.leader),
    reputation:typeof q.reputation==='number'?q.reputation:null,
    stations:Array.isArray(q.spaceStations)?q.spaceStations.length:(typeof q.spaceStations==='number'?q.spaceStations:null),
    buildings:Array.isArray(q.buildings)?q.buildings.map(lv):null})).filter(q=>q.name);
  const ss=await tryget('/api/squadrons/allspacestations');
  const flat=o=>{const r={};for(const k in o||{}){const v=o[k];if(typeof v==='number'||typeof v==='boolean')r[k]=v}return r};
  const stations=((ss&&(ss.spaceStations||ss.results))||(Array.isArray(ss)?ss:[])).map(t=>({
    owner:nm(t.owner),name:t.name||null,system:t.system_parked?(t.system_parked.name||null):null,
    x:t.system_parked?t.system_parked.coordinate_x:null,y:t.system_parked?t.system_parked.coordinate_y:null,
    parked:!!t.system_parked,stats:flat(t)}));
  const ranks={}, rank_keys={};
  for(const cat of %(cats)s){ranks[cat]=[];
    for(let page=1;page<=8;page++){
      const d=await tryget('/api/rankings/player/'+cat+'?page='+page+'&rowsPerPage=50&sortBy=rank&descending=false&filter=&squadronOnly=false');
      const rows=(d&&(d.results||d.rows))||[];
      if(page===1&&rows[0]) rank_keys[cat]=Object.keys(rows[0]);
      for(const r of rows) ranks[cat].push({squadron:nm(r.squadron),user:nm(r.user),
        value:r.value&&typeof r.value==='object'?r.value.magnitude1:r.value});
      if(rows.length<50||(d&&d.totalResults&&page*50>=d.totalResults)) break;}}
  // Leader profiles, only for squadrons the rankings and the list left without building levels.
  const known=new Set(); for(const c in ranks) if(c.startsWith('squadron')) for(const r of ranks[c]) if(r.squadron) known.add(r.squadron);
  const profiles={}; let n=0;
  for(const q of list){ if(n>=%(cap)d) break;
    if(q.buildings||known.has(q.name)||!q.leader) continue; n++;
    const p=await tryget('/api/player/publicprofile/'+encodeURIComponent(q.leader));
    const sq=p&&(p.squadron||(p.data&&p.data.squadron));
    if(sq) profiles[q.name]={buildings:(sq.buildings||[]).map(lv),
      stations:typeof sq.spacestations==='number'?sq.spacestations:null}; }
  return {ok:true,own,list,stations,ranks,rank_keys,profiles,profiles_skipped:Math.max(0,list.filter(q=>!q.buildings&&!known.has(q.name)&&q.leader).length-n),
          errors,now:Date.now()/1000};
})()"""


def read_squads(port: int | None = None, user_data: str | None = None, shared: dict | None = None) -> dict:
    """Every squadron from the game server, or with ``shared`` only your own squadron from
    the game window, merged with the shared copy."""
    from relic_planner import cdp as cdplib
    p = cdplib.find_port(user_data, port)
    if not p:
        raise cdplib.CDPError("Stellar Odyssey is not running (no DevTools port found)")
    target = cdplib.pick_game_target(cdplib.page_targets(p))
    if not target:
        raise cdplib.CDPError("The game window was not found")
    s = cdplib.Session(target["webSocketDebuggerUrl"])
    try:
        cats = [c for c in RANKED if SQUAD_DUNGEONS or not c.endswith("dungeons")]
        expr = READ_EXPR % {"base": json.dumps(API_BASE), "cats": json.dumps(cats), "cap": PROFILE_CAP,
                            "dungeons": json.dumps(DUNGEONS if SQUAD_DUNGEONS else {}),
                            "live": "false" if shared else "true"}
        data = s.evaluate(expr, timeout=90.0)
    finally:
        s.close()
    if not isinstance(data, dict) or not data.get("ok"):
        raise cdplib.CDPError(f"Could not read squadrons: {data!r}")
    if shared:
        data.update(from_shared(shared))
    return data


def to_shared(data: dict) -> list[dict]:
    """Per listed squadron only: name, member counts, parked stations and bonus building levels."""
    return [{"name": r["name"], "members": r["members"], "max_members": r["max_members"], "stations": r["stations"],
             "levels": {k: v for k, v in r["levels"].items() if k in SHARED_LEVELS}}
            for r in build(dict(data, own=None))["squads"] if r["listed"]]


def from_shared(doc: dict) -> dict:
    sq = [q for q in doc.get("squads") or [] if isinstance(q, dict) and q.get("name")]
    return {"list": [{"name": q["name"], "members": q.get("members"), "max_members": q.get("max_members"),
                      "buildings": [{"name": k, "level": v} for k, v in (q.get("levels") or {}).items()]} for q in sq],
            "profiles": {q["name"]: {"stations": q.get("stations")} for q in sq},
            "stations": [], "ranks": {}, "shared_at": doc["generated_at"]}


def _num(v):
    try:
        return int(v) if v is not None and float(v) == int(float(v)) else (float(v) if v is not None else None)
    except (TypeError, ValueError):
        return None


def build(data: dict) -> dict:
    """Per squadron: building levels, parked stations, each bonus source and the totals."""
    squads: dict[str, dict] = {}

    def sq(name):
        return squads.setdefault(name, {"name": name, "levels": {}, "level_src": {}, "stations": None,
                                        "station_list": [], "members": None, "max_members": None,
                                        "leader": None, "reputation": None})

    for q in data.get("list") or []:
        s = sq(q["name"])
        for k in ("members", "max_members", "leader", "reputation"):
            s[k] = q.get(k)
        for b in q.get("buildings") or []:
            if b.get("name") and b.get("level") is not None:
                s["levels"][b["name"]] = b["level"]; s["level_src"][b["name"]] = "list"
    for cat, rows in (data.get("ranks") or {}).items():
        bname = RANKED.get(cat)
        for r in rows or []:
            v = _num(r.get("value"))
            if not r.get("squadron") or v is None or not bname:
                continue
            s = sq(r["squadron"])
            if bname not in s["level_src"] or s["level_src"][bname] == "rankings":
                s["levels"][bname] = max(v, s["levels"].get(bname) or 0)
                s["level_src"][bname] = "rankings"
    for name, p in (data.get("profiles") or {}).items():
        s = sq(name)
        for b in p.get("buildings") or []:
            if b.get("name") and b.get("level") is not None and b["name"] not in s["levels"]:
                s["levels"][b["name"]] = b["level"]; s["level_src"][b["name"]] = "profile"
        if p.get("stations") is not None:
            s["profile_stations"] = p["stations"]
    for t in data.get("stations") or []:
        if t.get("owner") and t.get("parked", True):
            s = sq(t["owner"])
            s["station_list"].append({k: t.get(k) for k in ("name", "system", "x", "y", "stats")})
    have_station_list = bool(data.get("stations"))
    own = data.get("own") or None
    if own and own.get("name"):
        s = sq(own["name"])
        s["own"] = True
        for b in own.get("buildings") or []:
            if b.get("name") and b.get("level") is not None:
                s["levels"][b["name"]] = b["level"]; s["level_src"][b["name"]] = "yours"

    # The squadron list is the live set: a squadron that is created shows up there, and one that is
    # disbanded drops out of it. Rankings and parked stations can still name a squadron for a while
    # after it is gone, so those rows are kept but marked unlisted and left out of the ranks.
    listed = {q["name"] for q in data.get("list") or [] if q.get("name")}
    rows = []
    for s in squads.values():
        if have_station_list or s["station_list"]:
            n, n_src = len(s["station_list"]), "stations list"
        elif s.get("profile_stations") is not None:
            n, n_src = s["profile_stations"], "profile"
        else:
            n, n_src = 0, "unknown"
        if s.get("own") and own.get("stations") is not None and own["stations"] != n:
            n, n_src = own["stations"], "yours"
        L = s["levels"]
        amp, tr, bar, forge, hq = (int(L.get(k) or 0) for k in ("Amplifier", "Trainer", "Barracks", "Forge", "headquarters"))
        ob, iv, ir, on = ((int(L.get(DUNGEONS[k]) or 0) if SQUAD_DUNGEONS else 0)
                          for k in ("battling", "gathering", "crafting", "exploring"))
        dob, div, dir_, don = dungeon_pct(ob), dungeon_pct(iv), dungeon_pct(ir), dungeon_pct(on)
        src = [
            {"source": f"Space Stations ({n} parked)", "key": "stations", "resources": STATION_PCT * n,
             "credits": STATION_PCT * n, "battle_xp": STATION_PCT * n, "gather_xp": STATION_PCT * n,
             "note": "Everywhere, per parked station"},
            {"source": f"Amplifier lvl {amp}", "key": "Amplifier", "resources": AMPLIFIER_PCT * amp,
             "credits": AMPLIFIER_PCT * amp, "note": "Off in systems another squadron claimed"},
            {"source": f"Trainer lvl {tr}", "key": "Trainer", "battle_xp": TRAINER_PCT * tr, "gather_xp": TRAINER_PCT * tr},
            {"source": f"Barracks lvl {bar}", "key": "Barracks", "battling": barracks_pct(bar),
             "note": "Battle boost vs NPCs; off in systems another squadron claimed"},
            {"source": f"Forge lvl {forge}", "key": "Forge", "craft_chance": FORGE_PCT * forge,
             "craftron": FORGE_PCT * forge,
             "note": "Chance of +50% crafting XP; Craftron 3000 XP x(1 + 3%/lvl); +3%/lvl dungeon crafting power"},
        ] + ([
            {"source": f"Obsidian Bastion lvl {ob}", "key": "Obsidian Bastion", "battle_xp": dob, "credits": dob,
             "note": "Squadron dungeon, highest level cleared"},
            {"source": f"Ivory Caves lvl {iv}", "key": "Ivory Caves", "gather_xp": div, "resources": div,
             "note": "Squadron dungeon, highest level cleared"},
            {"source": f"Iron Graveyard lvl {ir}", "key": "Iron Graveyard", "craft_xp": dir_, "craftron": dir_,
             "note": "Squadron dungeon; crafting XP and Craftron 3000 XP"},
            {"source": f"Onyx Horizon lvl {on}", "key": "Onyx Horizon", "explore_xp": don, "dust": don,
             "note": "Squadron dungeon; exploring XP and cosmic dust, Voyager included"},
        ] if SQUAD_DUNGEONS else []) + [
            {"source": f"Headquarters lvl {hq}", "key": "headquarters", "badge_mult": hq + 1 if hq else None,
             "note": "Battlefield squadron badge pool x(level+1), +1,000/level a day"},
        ]
        tot = {k: sum(x.get(k) or 0 for x in src)
               for k in ("resources", "credits", "battle_xp", "gather_xp", "craft_xp", "explore_xp", "dust")}
        # The game multiplies Craftron XP by the Forge and the Iron Graveyard bonus one after the other.
        tot["craftron"] = round(((1 + FORGE_PCT * forge / 100) * (1 + dir_ / 100) - 1) * 100)
        enemy = {"resources": STATION_PCT * n + div, "credits": STATION_PCT * n + dob}
        missing = [k for k in ("Amplifier", "Trainer", "Barracks", "Forge") if k not in L]
        rows.append({"name": s["name"], "own": bool(s.get("own")),
                     "listed": not listed or s["name"] in listed or bool(s.get("own")), "members": s["members"],
                     "max_members": s["max_members"], "leader": s["leader"], "reputation": s["reputation"],
                     "stations": n, "stations_src": n_src, "station_list": s["station_list"],
                     "levels": {k: L.get(k) for k in BUILDINGS + (tuple(DUNGEONS.values()) if SQUAD_DUNGEONS else ()) if k in L},
                     "level_src": s["level_src"], "missing": missing, "sources": src, "total": tot,
                     "in_enemy_space": dict(enemy, battle_xp=tot["battle_xp"], gather_xp=tot["gather_xp"]),
                     "barracks": barracks_pct(bar), "forge_chance": FORGE_PCT * forge})
    rows.sort(key=lambda r: (-r["total"]["resources"], -r["total"]["battle_xp"], r["name"].lower()))
    return {"ok": True, "read_at": data.get("now"), "squads": rows, "dungeons": SQUAD_DUNGEONS, "errors": data.get("errors") or [],
            "profiles_skipped": data.get("profiles_skipped") or 0,
            "rank_keys": data.get("rank_keys") or {}}


# ---------- history: one snapshot per UTC day, so squadrons can be compared over time
HISTORY_KEYS = {"st": lambda r: r["stations"], "amp": lambda r: r["levels"].get("Amplifier"),
                "tr": lambda r: r["levels"].get("Trainer"), "bar": lambda r: r["levels"].get("Barracks"),
                "forge": lambda r: r["levels"].get("Forge"), "hq": lambda r: r["levels"].get("headquarters"),
                "mem": lambda r: r["members"], "res": lambda r: r["total"]["resources"],
                "cred": lambda r: r["total"]["credits"], "bxp": lambda r: r["total"]["battle_xp"],
                "gxp": lambda r: r["total"]["gather_xp"], "batt": lambda r: r["barracks"],
                "craft": lambda r: r["forge_chance"], "cft": lambda r: r["total"]["craftron"],
                "enemy": lambda r: r["in_enemy_space"]["resources"]}
RANK_KEYS = ("res", "bxp", "batt", "craft", "enemy", "st")


def snapshot(data: dict) -> dict:
    """Compact per-squadron values and ranks (ties share a rank) from one read."""
    v = build(data)
    t = float(data.get("now") or time.time())
    out = {}
    for r in v["squads"]:
        out[r["name"]] = {k: f(r) for k, f in HISTORY_KEYS.items()}
        if r["own"]:
            out[r["name"]]["own"] = 1
        if not r["listed"]:
            out[r["name"]]["gone"] = 1
    live = [x for x in out.values() if not x.get("gone")]
    for k in RANK_KEYS:
        vals = sorted((x[k] or 0 for x in live), reverse=True)
        first = {}
        for i, x in enumerate(vals):
            first.setdefault(x, i + 1)
        for x in live:
            x["r_" + k] = first[x[k] or 0]
    return {"t": t, "day": time.strftime("%Y-%m-%d", time.gmtime(t)), "n": len(live), "squads": out}


def record_history(path: Path, data: dict) -> None:
    """Append today's snapshot; a later read the same day replaces it when the file is loaded."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(snapshot(data), separators=(",", ":")) + "\n")


def load_history(path: Path) -> list[dict]:
    days = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            snap = json.loads(line)
            days[snap["day"]] = snap   # last read of the day wins
        except (ValueError, KeyError, TypeError):
            continue
    return [days[d] for d in sorted(days)]


try:
    from stellar_dashboard.addons import Addon
except ImportError:  # tests import build() without the dashboard
    Addon = object


def _json(obj, code=200):
    return json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json", code


class SquadsAddon(Addon):
    """Serves the last saved read at once, and reads the game again in the background when
    that read is older than CACHE_SECONDS (or when Refresh is pressed)."""
    name = "squads"

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.error = None
        self.at = 0.0            # when self.data was read (epoch seconds)
        self.tried = 0.0         # last read attempt, so a failing read is not retried on every request
        self.busy = False
        self.reader = None
        self.save = None

    def start(self, ctx):
        self.reader = ctx.reader
        folder = Path(ctx.data_home) / "squads"
        folder.mkdir(parents=True, exist_ok=True)
        self.save = folder / "last_read.json"
        self.history = folder / "history.jsonl"
        from relic_planner.shared import SharedFeed
        self.feed = SharedFeed("squads.json", "squads", folder, enabled=not getattr(ctx.args, "no_shared_data", False))
        try:
            self.data = json.loads(self.save.read_text(encoding="utf-8"))
            self.at = float(self.data.get("now") or self.save.stat().st_mtime)
        except (OSError, ValueError, TypeError):
            self.data = None
        if self.data and not self.history.exists():   # start the history with the read already saved
            try:
                record_history(self.history, self.data)
            except Exception:  # noqa: BLE001 - history is optional
                pass

    def _read(self):
        r = self.reader
        return read_squads(getattr(r, "port", None) or getattr(r, "port_arg", None), getattr(r, "user_data", None),
                           shared=self.feed.fresh(SHARED_MAX_AGE))

    def _update(self):
        try:
            data = self._read()
            with self.lock:
                self.data, self.error, self.at = data, None, float(data.get("now") or time.time())
            try:
                self.save.write_text(json.dumps(data), encoding="utf-8")
                record_history(self.history, data)
            except Exception:  # noqa: BLE001 - saving should not break the tab
                pass
        except Exception as exc:  # noqa: BLE001 - shown on the page
            with self.lock:
                self.error = str(exc)
        finally:
            with self.lock:
                self.busy = False

    def _kick(self, force):
        """Start a background read if one is due. Call with the lock held."""
        now = time.time()
        newer = (self.data is not None and now - self.tried > 120
                 and self.feed.newer_than(self.data.get("shared_at") or 0, SHARED_MAX_AGE, now))
        due = force or newer or (now - self.at > CACHE_SECONDS and now - self.tried > 120)
        if due and not self.busy:
            self.busy, self.tried = True, now
            threading.Thread(target=self._update, daemon=True, name="squads-read").start()

    def handle_get(self, path, query):
        if path == "/api/squads/history":
            return _json({"ok": True, "days": load_history(self.history)})
        if path != "/api/squads":
            return None
        with self.lock:
            self._kick(query.get("refresh") == "1")
            data, error, busy, at = self.data, self.error, self.busy, self.at
        if data is None:
            return _json({"ok": False, "updating": busy,
                          "why": "Reading every squadron for the first time…" if busy else (error or "No data yet.")})
        try:
            v = build(data)
        except Exception as exc:  # noqa: BLE001 - shown on the page
            return _json({"ok": False, "updating": busy, "why": f"Could not work out the bonuses: {exc}"})
        v.update(updating=busy, read_at=at, next_update=at + CACHE_SECONDS, history_days=len(load_history(self.history)))
        if error and not busy:
            v["errors"] = [f"Last update failed, showing the saved data: {error}"] + v["errors"]
        return _json(v)

    def page(self):
        return PANEL.read_text(encoding="utf-8")
