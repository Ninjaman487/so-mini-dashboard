"""Squad Bonuses tab."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
PANEL = HERE.with_name("squads_panel.html")
CACHE_SECONDS = 24 * 3600
SHARED_MAX_AGE = 1.25 * 24 * 3600

STATION_PCT = 5              # per parked station: credits+resources, battling+gathering XP
AMPLIFIER_PCT = 2            # per level: credits+resources
TRAINER_PCT = 1              # per level: battling+gathering XP
FORGE_PCT = 3                # per level: chance of +50% crafting XP, and dungeon crafting power
BUILDINGS = ("Amplifier", "Trainer", "Barracks", "Forge", "headquarters", "Academy", "Storage")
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


READ_EXPR = r"""(()=>{
  const lv=b=>({name:b&&b.name,level:typeof (b&&b.level)==='number'?b.level:null});
  let app=null; const root=document.querySelector('#q-app');
  if(root&&root.__vue_app__) app=root.__vue_app__;
  if(!app){for(const n of document.querySelectorAll('body *')){if(n.__vue_app__){app=n.__vue_app__;break}}}
  let own=null;
  if(app&&app.config.globalProperties.$pinia){const s=app.config.globalProperties.$pinia.state.value;
    const Q=s.squadronStore||{};
    let sq=null; for(const k in s){const v=s[k]; if(v&&v.squadron&&typeof v.squadron==='object'&&v.squadron.name){sq=v.squadron;break}}
    if(sq){const st=(Q.spaceStations||[]);
      const ds=(sq.dungeons&&sq.dungeons.statistics)||{}, dn=%(dungeons)s;
      own={name:sq.name,buildings:(Array.isArray(sq.buildings)?sq.buildings.map(lv):[]).concat(
             Object.keys(dn).filter(k=>ds[k+'Runs']&&typeof ds[k+'Runs'].highest==='number')
               .map(k=>({name:dn[k],level:ds[k+'Runs'].highest}))),
           stations:st.length?st.filter(t=>t&&t.system_parked).length:null};}}
  return {ok:true,own,errors:[],now:Date.now()/1000};
})()"""


def _name(v):
    return v if isinstance(v, str) or v is None else (v.get("name") or v.get("username")) if isinstance(v, dict) else None


def _rows(d, *keys):
    if isinstance(d, list):
        return d
    d = d if isinstance(d, dict) else {}
    return next((d[k] for k in keys if isinstance(d.get(k), list)), [])


def _lv(b):
    b = b if isinstance(b, dict) else {}
    return {"name": b.get("name"), "level": b["level"] if isinstance(b.get("level"), (int, float)) else None}


def _count(v):
    return len(v) if isinstance(v, list) else v if isinstance(v, (int, float)) else None


def seen_squads(capture) -> dict:
    """Squadron lists, stations, rankings and profiles the game itself loaded."""
    _, al = capture.get("/api/squadrons/all")
    lst = [{"name": q.get("name"), "members": _count(q.get("members")),
            "max_members": q.get("maxMembers") if isinstance(q.get("maxMembers"), (int, float)) else None,
            "leader": _name(q.get("leader")), "reputation": q.get("reputation") if isinstance(q.get("reputation"), (int, float)) else None,
            "stations": _count(q.get("spaceStations")),
            "buildings": [_lv(b) for b in q["buildings"]] if isinstance(q.get("buildings"), list) else None}
           for q in _rows(al, "squadronList", "squadrons", "results") if isinstance(q, dict) and q.get("name")]
    _, ss = capture.get("/api/squadrons/allspacestations")
    stations = []
    for t in _rows(ss, "spaceStations", "results"):
        if not isinstance(t, dict):
            continue
        sp = t.get("system_parked") if isinstance(t.get("system_parked"), dict) else None
        stations.append({"owner": _name(t.get("owner")), "name": t.get("name"), "system": sp and sp.get("name"),
                         "x": sp and sp.get("coordinate_x"), "y": sp and sp.get("coordinate_y"), "parked": bool(sp),
                         "stats": {k: v for k, v in t.items() if isinstance(v, (int, float, bool))}})
    ranks = {}
    for url, _, d in reversed(capture.find("/api/rankings/player/")):
        cat = url.split("?")[0].rsplit("/", 1)[-1]
        if cat in RANKED:
            ranks.setdefault(cat, {})
            for r in _rows(d, "results", "rows"):
                if isinstance(r, dict) and _name(r.get("squadron")):
                    v = r.get("value")
                    ranks[cat][(_name(r.get("squadron")), _name(r.get("user")))] = {
                        "squadron": _name(r.get("squadron")), "user": _name(r.get("user")),
                        "value": v.get("magnitude1") if isinstance(v, dict) else v}
    profiles = {}
    for _, _, p in capture.find("/api/player/publicprofile/"):
        sq = p.get("squadron") or (p.get("data") or {}).get("squadron") if isinstance(p, dict) else None
        if isinstance(sq, dict) and sq.get("name") and sq["name"] not in profiles:
            profiles[sq["name"]] = {"buildings": [_lv(b) for b in sq.get("buildings") or []],
                                    "stations": sq.get("spacestations") if isinstance(sq.get("spacestations"), (int, float)) else None}
    return {"list": lst, "stations": stations, "ranks": {k: list(v.values()) for k, v in ranks.items()},
            "profiles": profiles}


def read_squads(port: int | None = None, user_data: str | None = None, shared: dict | None = None,
                capture=None) -> dict:
    """Your own squadron from the game window, with the shared copy or what the game itself loaded."""
    from relic_planner import cdp as cdplib
    p = cdplib.find_port(user_data, port)
    if not p:
        raise cdplib.CDPError("Stellar Odyssey is not running (no DevTools port found)")
    target = cdplib.pick_game_target(cdplib.page_targets(p))
    if not target:
        raise cdplib.CDPError("The game window was not found")
    s = cdplib.Session(target["webSocketDebuggerUrl"])
    try:
        data = s.evaluate(READ_EXPR % {"dungeons": json.dumps(DUNGEONS if SQUAD_DUNGEONS else {})}, timeout=10.0)
    finally:
        s.close()
    if not isinstance(data, dict) or not data.get("ok"):
        raise cdplib.CDPError(f"Could not read squadrons: {data!r}")
    if shared:
        data.update(from_shared(shared))
    elif capture:
        data.update(seen_squads(capture))
    if not data.get("list") and not data.get("ranks"):
        data["errors"].append("No squadron list yet. Open the squadron list in the game.")
    return data


def own_from_user(user: dict) -> dict | None:
    """Your squadron from the game API's /user: its name and parked stations (building levels come from the
    game window or the shared list)."""
    sq = (user or {}).get("squadron")
    if not isinstance(sq, dict) or not sq.get("name"):
        return None
    st = user.get("squadronSpaceStations")
    return {"name": sq["name"], "buildings": [_lv(b) for b in sq.get("buildings") or [] if isinstance(b, dict)],
            "stations": len(st) if isinstance(st, list) else None}


def read_squads_api(user: dict | None, shared: dict | None = None, api_data: dict | None = None) -> dict:
    """The Squad Bonuses read from the game API: building levels from the squadron rankings, parked stations,
    and your squadron. Member counts come from the shared list when there is one."""
    data = {"ok": True, "own": own_from_user(user), "errors": [], "now": time.time(), "source": "api"}
    if shared:
        data.update(from_shared(shared))
    if api_data:
        data.update(api_data)
        if shared:      # the shared list's levels and stations are older than the API's
            for q in data.get("list") or []:
                q["buildings"] = []
            data["profiles"] = {}
    if not data.get("list") and not data.get("ranks"):
        data["errors"].append("No squadron list yet: it is not in the game API and the shared list is not available.")
    return data


# Squadron rankings that give each squadron's building (and squadron dungeon) levels.
API_TITLES = {"squadronamplifier": "amplifier", "squadrontrainer": "trainer", "squadronbarracks": "barracks",
              "squadronforge": "forge", "squadronheadquarters": "headquarters",
              "battlingdungeons": "obsidian", "gatheringdungeons": "ivory", "craftingdungeons": "iron graveyard",
              "exploringdungeons": "onyx"}
API_EVERY = 24 * 3600


def api_routes(api) -> dict:
    """Ask the API client for the rankings and stations the tab needs, once a day. Returns {category: route}."""
    from stellar_dashboard.api import keyed_rankings
    api.want("/public/rankings", API_EVERY)
    api.want("/public/stations", API_EVERY)
    titles = {k: v for k, v in API_TITLES.items() if SQUAD_DUNGEONS or not k.endswith("dungeons")}
    keys = keyed_rankings(api.get("/public/rankings")[1], titles, scope="squadron")
    routes = {cat: f"/public/rankings/{key}" for cat, key in keys.items()}
    for ep in routes.values():
        api.want(ep, API_EVERY)
    return routes


def from_api(api, routes: dict) -> dict:
    """Building levels from the squadron rankings and parked stations from /stations."""
    ranks = {}
    for cat, ep in routes.items():
        body = api.get(ep)[1]
        rows = body.get("results") if isinstance(body, dict) else None
        ranks[cat] = [{"squadron": r.get("squadron"), "user": r.get("user"),
                       "value": (r.get("value") or {}).get("magnitude1")}
                      for r in rows or [] if isinstance(r, dict) and r.get("squadron")]
    body = api.get("/public/stations")[1]
    stations = [{"owner": t.get("squadron"), "name": t.get("name"), "system": None, "x": t.get("x"), "y": t.get("y"),
                 "parked": True, "stats": {}}
                for t in (body.get("stations") if isinstance(body, dict) else None) or []
                if isinstance(t, dict) and t.get("squadron")]
    return {"ranks": ranks, "stations": stations}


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
    return {"ok": True, "read_at": data.get("now"), "squads": rows, "dungeons": SQUAD_DUNGEONS, "errors": data.get("errors") or []}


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
    name = "squads"

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.error = None
        self.at = 0.0            # when self.data was read (epoch seconds)
        self.tried = 0.0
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
        if self.data and not self.history.exists():
            try:
                record_history(self.history, self.data)
            except Exception:  # noqa: BLE001 - history is optional
                pass

    def _read(self):
        r = self.reader
        api = getattr(r, "api", None)
        user = api.user()[1] if api else None
        routes = api_routes(api) if api and api.key else {}
        if routes and all(api.get(ep)[0] for ep in routes.values()) and api.get("/public/stations")[0]:
            return read_squads_api(user, self.feed.fresh(SHARED_MAX_AGE), from_api(api, routes))
        try:
            data = read_squads(getattr(r, "port", None) or getattr(r, "port_arg", None), getattr(r, "user_data", None),
                               shared=self.feed.fresh(SHARED_MAX_AGE), capture=getattr(r, "capture", None))
        except Exception:  # noqa: BLE001 - the game window is optional when the API has your squadron
            if not user:
                raise
            return read_squads_api(user, self.feed.fresh(SHARED_MAX_AGE))
        if not data.get("own") and user:
            data["own"] = own_from_user(user)
        return data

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
        """Start a read if due. Call with the lock held."""
        now = time.time()
        newer = (self.data is not None and now - self.tried > 120
                 and self.feed.newer_than(self.data.get("shared_at") or 0, SHARED_MAX_AGE, now))
        cap = getattr(self.reader, "capture", None)
        newer = newer or bool(cap and cap.newest(("/api/squadrons/", "/api/rankings/player/squadron", "/api/player/publicprofile/"))
                              > max(self.at, self.tried))
        api = getattr(self.reader, "api", None)
        if api and api.key:
            routes = api_routes(api)
            got = [api.get(ep)[0] or 0 for ep in list(routes.values()) + ["/public/stations"]]
            newer = newer or bool(routes and all(got) and min(got) > max(self.at, self.tried))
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
                          "why": "Reading…" if busy else (error or "No data yet.")})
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
