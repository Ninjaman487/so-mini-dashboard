"""Stats and Upgrades tab: your five Squad Dungeon stats from your account, and what the next upgrade adds.

Squad Dungeon stats follow docs/SQUAD_DUNGEON_FORMULAS.md: no rounding until the end, then floored.
Solo stats are the same without the PvP tiles and the Forge.

The upgrade planner tries one step of each upgrade on a copy of your account and works out the new
stats, the Relics per solo run (same simulation and relic formula as the Dungeons tab) and the Squad
Craft stat. Costs:

  Technology skill    next point at level L costs 2 x (L + 1) Quantum Cores, up to level 100
  Craftron 3000 level each of its upgrade materials, by the base module level cost table
  Craftron 3000 tier  Stellarium: tier n costs n, doubled from tier 100 and again every 50 tiers
  Forge               squadron Water, Nitrogen, Sulfur, Carbon: 1,000,000 x (L+1)^1.6; Silicon: 10,000 x (L+1)^1.6
                      (x2 and ^1.7 from level 250, x3 from 300)
  Gear                no cost here: a better part comes from crafting or the market
"""
from __future__ import annotations

import copy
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

# Technology skills that change a dungeon stat or the relics a run pays, in the Technology page's order.
TECH = (
    ("battling_weapon_boost", "Weapon Boost"),
    ("battling_precision_boost", "Precision Boost"),
    ("battling_evasion_boost", "Evasion Boost"),
    ("battling_hull_boost", "Hull Boost"),
    ("gathering_rare_base_drop", "Rare Base Drop"),
    ("gathering_common_base_drop", "Common Base Drop"),
    ("voyager_reward_boost", "Voyager Reward Boost"),
    ("base_module_efficiency_boost", "Module Efficiency Boost"),
    ("dungeon_battle_boost", "Dungeon Battle Boost"),
    ("dungeon_gather_boost", "Dungeon Gather Boost"),
    ("dungeon_craft_boost", "Dungeon Craft Boost"),
    ("dungeon_explore_boost", "Dungeon Explore Boost"),
    ("dungeon_reward_boost", "Dungeon Reward Boost"),
)
MAX_SKILL = 100
TECH_STEP = 5
CRAFTRON_LEVEL_STEP = 10
CRAFTRON_TIER_STEP = 1
GEAR_STEP = 0.10
FORGE_COMMON = ("water", "nitrogen", "sulfur", "carbon")
FORGE_RARE = "silicon"


# ---------- costs

def skill_cost(frm: int, to: int) -> int:
    """Quantum Cores to raise a Technology skill from ``frm`` to ``to``."""
    return max(0, to * (to + 1) - frm * (frm + 1))


def _tri(n: int) -> float:
    return n * (n + 1) / 2


def module_level_total(n: int) -> float:
    """Total material cost of a base module at level ``n`` (each upgrade material)."""
    bands = ((600, 1), (1000, 2), (1500, 4), (1750, 8), (2000, 16), (math.inf, 64))
    total, lo = 0.0, 0
    for hi, mult in bands:
        if lo == 0:
            total = _tri(min(n, hi))
        else:
            total += (_tri(min(n, hi)) - _tri(lo)) * mult
        if n <= hi:
            break
        lo = hi
    return total


def module_level_cost(frm: int, to: int) -> int:
    return max(0, math.floor(module_level_total(to) - module_level_total(frm)))


def tier_cost(frm: int, to: int) -> int:
    """Stellarium to raise a base module's tier."""
    def one(n):
        return n * (2 ** ((n - 100) // 50 + 1) if n >= 100 else 1)
    return sum(one(n) for n in range(frm + 1, to + 1))


def forge_cost(level: int) -> dict:
    """Squadron resources for the next Forge level."""
    mult, power = (1, 0.6) if level < 250 else (2, 0.7) if level < 300 else (3, 0.7)
    nxt = level + 1
    common = math.floor(1e6 * mult * nxt * nxt ** power)
    rare = math.floor(1e4 * mult * nxt * nxt ** power)
    return {**{r: common for r in FORGE_COMMON}, FORGE_RARE: rare}


# ---------- stats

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


# ---------- upgrades

def _have(user, name):
    if name == "quantum_cores":
        return _num((user.get("currency") or {}).get("quantum_cores"))
    if name == "stellarium":
        return _num((user.get("base") or {}).get("stellarium"))
    for m in user.get("materials") or []:
        if (m or {}).get("name") == name:
            return _num(m.get("quantity")) or 0
    return 0 if user.get("materials") is not None else None


def _squad_have(user, name):
    return _num(((user.get("squadron") or {}).get("currency") or {}).get(name))


def options(user: dict) -> list[dict]:
    """One step of each upgrade: {key, group, label, step, cost: [{name, amount, have}], user: changed copy}."""
    out = []
    if not isinstance(user, dict):
        return out
    for skill, label in TECH:
        cur = _skill(user, skill)
        if cur is None:
            continue
        cur = int(cur)
        to = min(MAX_SKILL, cur + TECH_STEP)
        u = copy.deepcopy(user)
        u["skills"][skill] = to
        qc = skill_cost(cur, to)
        out.append({"key": f"tech:{skill}", "group": "Technology", "label": label,
                    "step": f"{cur} → {to}" if to > cur else f"{cur} (max)", "maxed": to <= cur, "points": to - cur,
                    "cost": [{"name": "Quantum Cores", "amount": qc, "have": _have(user, "quantum_cores")}] if qc else [],
                    "user": u})
    m = craftron(user)
    if m:
        lv, tier = int(m.get("level") or 0), int(m.get("tier") or 0)
        u = copy.deepcopy(user)
        craftron(u)["level"] = lv + CRAFTRON_LEVEL_STEP
        amt = module_level_cost(lv, lv + CRAFTRON_LEVEL_STEP)
        mats = m.get("upgradeWith") or m.get("uses") or []
        out.append({"key": "craftron:level", "group": "Craftron 3000", "label": "Craftron 3000 level",
                    "step": f"{lv:,} → {lv + CRAFTRON_LEVEL_STEP:,}",
                    "cost": [{"name": str(n).title(), "amount": amt, "have": _have(user, n)} for n in mats], "user": u})
        u = copy.deepcopy(user)
        craftron(u)["tier"] = tier + CRAFTRON_TIER_STEP
        out.append({"key": "craftron:tier", "group": "Craftron 3000", "label": "Craftron 3000 tier",
                    "step": f"{tier} → {tier + CRAFTRON_TIER_STEP}",
                    "cost": [{"name": "Stellarium", "amount": tier_cost(tier, tier + CRAFTRON_TIER_STEP),
                              "have": _have(user, "stellarium")}], "user": u})
    fl = forge_level(user)
    if fl is not None:
        u = copy.deepcopy(user)
        for b in u["squadron"].get("buildings") or []:
            if (b or {}).get("name") == "Forge":
                b["level"] = fl + 1
        if not any((b or {}).get("name") == "Forge" for b in u["squadron"].get("buildings") or []):
            u["squadron"].setdefault("buildings", []).append({"name": "Forge", "level": fl + 1})
        out.append({"key": "forge", "group": "Forge", "label": "Forge (squadron)", "step": f"{fl} → {fl + 1}",
                    "cost": [{"name": n.title(), "amount": a, "have": _squad_have(user, n), "squadron": True}
                             for n, a in forge_cost(fl).items()], "user": u})
    for slot in SLOTS:
        v = _part(user, slot)
        if v is None:
            continue
        u = copy.deepcopy(user)
        u["ship"][slot]["value"] = math.ceil(v * (1 + GEAR_STEP))
        out.append({"key": f"gear:{slot}", "group": "Gear", "label": f"{slot.title()} value",
                    "step": f"{v:,.0f} → {u['ship'][slot]['value']:,.0f} (+{GEAR_STEP:.0%})", "cost": [], "user": u})
    return out


class RelicCheck:
    """Relics per solo run for changed stats, from the Dungeons tab's last read (entrances, logs, stats)."""

    def __init__(self, dungeons_read: dict | None, user: dict):
        from relic_planner import formulas as F
        from relic_planner.relic_model import check_logs
        from relic_planner.upgrades import sample_dungeons
        d = dungeons_read or {}
        self.user0 = user
        self.stats = d.get("stats") if isinstance(d.get("stats"), dict) else None
        self.sample = sample_dungeons(d.get("dungeons") or [], d.get("logs") or []) if self.stats else []
        self.ok = bool(self.stats and self.sample)
        if not self.ok:
            return
        self.start = F.starting_level(self.stats.get("recent_clears"), self.stats.get("highest_cleared"))
        boost = _skill(user, "dungeon_reward_boost")
        self.model = check_logs(d.get("logs") or [], boost if boost is not None else self.stats.get("reward_boost"))
        self.raw0 = stats(user)["solo_raw"]
        self.base = self.per_run(user)

    def per_run(self, user: dict) -> float | None:
        import dataclasses
        from relic_planner.upgrades import relics_per_run
        if not self.ok:
            return None
        raw = stats(user)["solo_raw"]
        st = dict(self.stats)
        for k in STAT_NAMES:
            a, b = self.raw0.get(k), raw.get(k)
            if a and b and isinstance(st.get(k), (int, float)) and abs(b - a) > 1e-9:
                st[k] = math.floor((st[k] + 0.5) * b / a)
        model = self.model
        d_boost = (_skill(user, "dungeon_reward_boost") or 0) - (_skill(self.user0, "dungeon_reward_boost") or 0)
        if d_boost:
            model = dataclasses.replace(model, reward_boost=model.reward_boost + d_boost)
        return relics_per_run(st, self.sample, self.start, model)


def plan(user: dict, dungeons_read: dict | None) -> dict:
    """Every upgrade step with its cost, the stats it changes, Relics per run and Squad Craft."""
    if not isinstance(user, dict) or not user:
        return {"ok": False, "why": "Waiting for your account from the game API."}
    now = stats(user)
    try:
        rc = RelicCheck(dungeons_read, user)
    except Exception:  # noqa: BLE001 - the planner still shows Craft and stats
        rc = None
    relic_ok = bool(rc and rc.ok)
    rows = []
    for o in options(user):
        after = stats(o["user"])
        change = {}
        for k in STAT_NAMES:
            a, b = now["solo_raw"].get(k), after["solo_raw"].get(k)
            change[k] = (b / a - 1) * 100 if a and b else None
        relics = None
        if relic_ok and not o.get("maxed"):
            try:
                relics = rc.per_run(o["user"]) - rc.base
            except Exception:  # noqa: BLE001
                relics = None
        c0, c1 = now["squad"].get("craft"), after["squad"].get("craft")
        if c0 is None:
            c0, c1 = now["solo"].get("craft"), after["solo"].get("craft")
        afford = None
        if o["cost"]:
            haves = [c["have"] for c in o["cost"]]
            afford = None if None in haves else all(c["have"] >= c["amount"] for c in o["cost"])
        qc = next((c["amount"] for c in o["cost"] if c["name"] == "Quantum Cores"), None)
        rows.append({"key": o["key"], "group": o["group"], "label": o["label"], "step": o["step"],
                     "maxed": bool(o.get("maxed")), "cost": o["cost"], "afford": afford,
                     "change": {k: round(v, 3) for k, v in change.items() if v}, "relics": relics,
                     "craft": (c1 - c0) if c0 is not None and c1 is not None else None,
                     "craft_pct": ((c1 / c0 - 1) * 100) if c0 and c1 is not None else None,
                     "relics_per_1k_qc": (relics * 1000 / qc) if relics is not None and qc else None,
                     "craft_per_1k_qc": ((c1 - c0) * 1000 / qc) if qc and c0 is not None and c1 is not None else None})
    return {"ok": True, "relics_known": relic_ok, "relics_per_run": rc.base if relic_ok else None,
            "start_level": rc.start if relic_ok else None, "layouts": len(rc.sample) if relic_ok else 0,
            "craft_now": now["squad"].get("craft"), "options": rows,
            "why_no_relics": None if relic_ok else "Open the Dungeons tab once so it reads your entrances; Relics per run come from that read."}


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
    return {"ok": True, "stats": rows, "tiles": tiles, "forge": forge_level(user),
            "plan": plan(user, dungeons_read)}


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
