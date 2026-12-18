"""Dungeon Stats tab: your five Squad Dungeon stats from your account.

Squad Dungeon stats follow docs/SQUAD_DUNGEON_FORMULAS.md: no rounding until the end, then floored.
Solo stats are the same without the PvP tiles and the Forge.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from stellar_dashboard.addons import Addon

PANEL = Path(__file__).resolve().with_name("squadstats_panel.html")
STAT_NAMES = ("damage", "hp", "gather", "craft", "explore")
STAT_LABELS = {"damage": "Damage", "hp": "HP", "gather": "Gather", "craft": "Craft", "explore": "Explore"}
ACTIVITY = {"damage": "battling", "hp": "battling", "gather": "gathering", "craft": "crafting", "explore": "exploring"}
SETUP_KEYS = {"battling": "battle", "gathering": "gather", "crafting": "craft", "exploring": "explore"}
SLOTS = ("weapon", "shield", "laser", "probes", "engine", "sensors")
FORGE_PCT = 3



def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    if isinstance(v, dict):
        for k in ("level", "value", "points", "current"):
            if k in v:
                return _num(v[k])
    return None


def _skill(user, name):
    sk = user.get("skills") if isinstance(user.get("skills"), dict) else {}
    return _num(sk.get(name))


def _pet(user, name) -> float:
    for s in user.get("pet_slots") or []:
        p = (s or {}).get("pet") or {}
        if p.get("name") == name and isinstance(p.get("level"), (int, float)):
            return 1 + p["level"] / 100
    return 1.0


def _part(user, slot):
    return _num(((user.get("ship") or {}).get(slot) or {}).get("value"))


def craftron(user) -> dict | None:
    """The Craftron 3000 module from /public/user, or None when it isn't unlocked."""
    for m in (user.get("base") or {}).get("modules") or []:
        if (m or {}).get("name") == "Craftron 3000" and m.get("unlocked"):
            return m
    return None


def craftron_value(user) -> float:
    """Level x (1 + tier/100) x (1 + Module Efficiency/100), 0 when it isn't running."""
    m = craftron(user)
    if not m or not m.get("active"):
        return 0.0
    eff = _skill(user, "base_module_efficiency_boost") or 0
    return (m.get("level") or 0) * (1 + (m.get("tier") or 0) / 100) * (1 + eff / 100)


def pvp_tiles(user) -> dict | None:
    """Your squadron's held PvP Battlefield tile bonuses by type, or None when /user has none listed."""
    rows = user.get("battlefield")
    if not isinstance(rows, list):
        return None
    out = dict.fromkeys(("battling", "gathering", "crafting", "exploring", "dungeon"), 0.0)
    for t in rows:
        rw = (t or {}).get("rewards") or {}
        kind = rw.get("bonus") or rw.get("boostType")
        amt = rw.get("amount") if rw.get("amount") is not None else rw.get("boostPercentage")
        if kind in out and isinstance(amt, (int, float)):
            out[kind] += amt
    return out


def forge_level(user) -> int | None:
    sq = user.get("squadron")
    if not isinstance(sq, dict):
        return None
    for b in sq.get("buildings") or []:
        if (b or {}).get("name") == "Forge":
            return int(b.get("level") or 0)
    return 0


def _setup(user, activity):
    dn = (user.get("dungeons") or {}).get(activity) or {}
    short = SETUP_KEYS[activity]
    boost, tier = _num(dn.get(f"{short}_boost")), _num(dn.get(f"{short}_tier"))
    tech = _skill(user, f"dungeon_{short}_boost")
    if boost is None or tier is None or tech is None:
        return None
    return (1 + boost / 100) * (1 + tier / 100) * (1 + tech / 100)


def breakdown(user: dict) -> dict:
    """Each stat's base and multipliers: {stat: {"base": (label, value), "terms": [(label, x)], ...}}.
    A stat whose inputs are missing is None."""
    out = dict.fromkeys(STAT_NAMES)
    if not isinstance(user, dict):
        return out
    st = user.get("stats") or {}
    pts = [_num(st.get(k)) for k in ("power", "precision", "evasion", "hull", "available")]
    sb = sum(pts) // 4 if None not in pts else None
    sk = lambda *names: [_skill(user, n) for n in names]
    tiles = pvp_tiles(user)
    forge = forge_level(user)

    def add(stat, base, terms):
        if base is None or any(v is None for _, v in terms):
            return
        act = ACTIVITY[stat]
        setup = _setup(user, act)
        if setup is None:
            return
        terms = terms + [("Dungeon Setup", setup)]
        squad = []
        if tiles is not None:
            squad.append(("PvP tiles", 1 + (tiles[act] + tiles["dungeon"]) / 100))
        if stat == "craft" and forge is not None:
            squad.append(("Forge", 1 + FORGE_PCT * forge / 100))
        out[stat] = {"base": base, "terms": terms, "squad_terms": squad,
                     "squad_known": tiles is not None and (stat != "craft" or forge is not None)}

    atk = sk("battling_weapon_boost", "battling_precision_boost")
    w = _part(user, "weapon")
    add("damage", ("Stat points / 4 + Weapon", sb + w) if sb is not None and w is not None else None,
        [("Technology", None if None in atk else 1 + sum(atk) / 100), ("Dragon", _pet(user, "Dragon"))])
    dfn = sk("battling_evasion_boost", "battling_hull_boost")
    s = _part(user, "shield")
    clones = user.get("clones")
    add("hp", ("Stat points / 4 + Shield", sb + s) if sb is not None and s is not None else None,
        [("Technology", None if None in dfn else 1 + sum(dfn) / 100),
         ("Clones", len(clones) if isinstance(clones, list) else None), ("Dragon", _pet(user, "Dragon"))])
    drop = sk("gathering_rare_base_drop", "gathering_common_base_drop")
    la, pr = _part(user, "laser"), _part(user, "probes")
    droids = user.get("droids")
    add("gather", ("Laser + Probes", la + pr) if la is not None and pr is not None else None,
        [("Technology", None if None in drop else 1 + sum(drop) / 100),
         ("Droids", len(droids) if isinstance(droids, list) else None), ("Dog", _pet(user, "Dog"))])
    level = _num((user.get("levels") or {}).get("crafting_level"))
    parts = [_part(user, p) for p in SLOTS]
    add("craft", ("Crafting level", level) if level is not None else None,
        [("Gear", None if None in parts else 1 + sum(parts) / 1000),
         ("Craftron 3000", 1 + craftron_value(user) / 1000 if _skill(user, "base_module_efficiency_boost") is not None else None),
         ("Cat", _pet(user, "Cat"))])
    en, se = _part(user, "engine"), _part(user, "sensors")
    voy = _skill(user, "voyager_reward_boost")
    add("explore", ("Engine + Sensors", en + se) if en is not None and se is not None else None,
        [("Voyager", None if voy is None else 1 + 2 * voy / 100), ("Owl", _pet(user, "Owl"))])
    return out


def stats(user: dict) -> dict:
    """{"solo": {stat: int}, "squad": {stat: int}, "solo_raw": {stat: float}} from /public/user."""
    solo, squad, raw = {}, {}, {}
    for k, b in breakdown(user).items():
        if not b:
            solo[k] = squad[k] = raw[k] = None
            continue
        v = b["base"][1]
        for _, x in b["terms"]:
            v *= x
        raw[k] = v
        solo[k] = math.floor(v)
        sq = v
        for _, x in b["squad_terms"]:
            sq *= x
        squad[k] = math.floor(sq) if b["squad_known"] else None
    return {"solo": solo, "squad": squad, "solo_raw": raw}


def view(user: dict | None, dungeons_read: dict | None) -> dict:
    """What the tab shows."""
    if not isinstance(user, dict) or not user:
        return {"ok": False, "why": "Add your game API key under API to see your stats."}
    b = breakdown(user)
    st = stats(user)
    tiles = pvp_tiles(user)
    rows = []
    for k in STAT_NAMES:
        x = b[k]
        rows.append({"stat": k, "label": STAT_LABELS[k], "solo": st["solo"][k], "squad": st["squad"][k],
                     "base": {"label": x["base"][0], "value": x["base"][1]} if x else None,
                     "terms": [{"label": n, "x": v} for n, v in x["terms"]] if x else [],
                     "squad_terms": [{"label": n, "x": v} for n, v in x["squad_terms"]] if x else []})
    return {"ok": True, "stats": rows, "tiles": tiles, "forge": forge_level(user)}


class SquadStatsAddon(Addon):
    name = "squadstats"
    tab = "squadstats"

    def __init__(self):
        self.reader = None
        self.read_file = None
        self._cache = (None, None, None)
        self.read_at = None

    def start(self, ctx):
        self.reader = ctx.reader
        self.read_file = Path(ctx.data_home) / "dungeons" / "last_read.json"

    def fresh(self):
        items = [{"label": "Account", "route": "/public/user", "max_age": 3 * 3600}]
        if self.read_at:
            items.insert(1, {"label": "Dungeons read", "at": self.read_at, "max_age": 6 * 3600})
        return items

    def _dungeons_read(self):
        try:
            d = json.loads(self.read_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return None
        self.read_at = d.get("now") if isinstance(d, dict) else None
        return d

    def handle_get(self, path, query):
        if path != "/api/squadstats":
            return None
        api = getattr(self.reader, "api", None)
        at, user = api.user() if api else (None, None)
        try:
            mtime = self.read_file.stat().st_mtime
        except (OSError, AttributeError):
            mtime = None
        key = (at, mtime)
        if self._cache[0] == key:
            body = self._cache[1]
        else:
            try:
                body = self.view(user, self._dungeons_read())
            except Exception as exc:  # noqa: BLE001 - shown on the page
                body = {"ok": False, "why": f"Could not work out your stats: {exc}"}
            body["user_at"] = at
            self._cache = (key, body, None)
        return json.dumps(body, default=str).encode(), "application/json", 200

    def view(self, user, dungeons_read):
        return view(user, dungeons_read)

    def page(self):
        return PANEL.read_text(encoding="utf-8")
