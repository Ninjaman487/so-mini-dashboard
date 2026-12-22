"""Crafting Levels tab: how many Crafting levels your Metal Scrap buys, and what changes that.

Craftron 3000: a one-shot conversion. You pick how much Metal Scrap to convert (up to all you own) and get
``floor(scrap * (1 + bonus/100))`` Crafting XP, where the bonus % is

    (Crafting level + 3 x Cat level + Global boost + Catalysts + Companions + PvP tiles)
    x (1 + Empire%/100) x (1 + Tech%/100) x Premium 1.10 x (1 + Module Boost/2000) x Body 1.10 (crafting body)
    x (1 + floor(3 x Forge level)/100) x (1 + Dungeon%/100) x 1.09^max(0, Crafting level - 180)

rounded to 2 decimals. Empire% = 100 x empirePower / (empirePower + 60,000). Module Boost is the Craftron 3000's
``floor(level x (1 + tier/100) x (1 + Module Efficiency/100))``. Dungeon% is the squadron's highest Crafting
dungeon run bonus. Your Crafting level rises during the conversion, so each level's XP uses the bonus at that
level: the plan converts level by level.

Blueprints: t = floor((50 x (1 + Tech%/100) + scrap the blueprint uses) x Mastery);
n = t x (1 + (Cat + Global + Body 10 + Dungeon + Companions)/100) x (1 + (PvP + Premium 10)/100)
x Forge (+50% per full 100% of 3 x Forge level, the rest as a chance; averaged here) x (1 + Starter 100%/100)
x (1 + Catalysts/100), floored.

The game API gives only the XP to your next level. Levels after the first are estimated at +10% a level.

The page does the maths in the browser; this file keeps a Python copy for the tests and serves your current
values from the game API.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from stellar_dashboard.addons import Addon

PANEL = Path(__file__).with_name("craft_levels_panel.html")

LEVEL_GROWTH = 1.10          # XP needed for the next level, per level (estimate)
MASTERY_BASE = 1.09          # XP Mastery per level above the anchor
MASTERY_ANCHOR = 180         # XP Mastery starts above this Crafting level
EMPIRE_H = 60_000            # Empire %: power / (power + this)
CAT_PCT = 3                  # per Cat level
PREMIUM_PCT = 10             # Subscription
BODY_PCT = 10                # crafting body bonus
FORGE_PCT = 3                # per Forge level
FORGE_BURST = 50             # blueprint +50% per full 100%
STARTER_PCT = 100
BLUEPRINT_BASE_XP = 50
CATALYST_BASE = 10
RARITY = {"normal": 1, "uncommon": 1.5, "rare": 2, "unique": 2.5, "epic": 3, "legendary": 4}
SLOTS = ("weapon", "shield", "laser", "probes", "engine", "sensors")
MAX_LEVELS = 5000
MAX_BLUEPRINTS = 100_000


def module_boost(level, tier, efficiency) -> int:
    return math.floor((level or 0) * (1 + (tier or 0) / 100) * (1 + (efficiency or 0) / 100))


def dungeon_bonus(highest) -> int:
    e = int(highest or 0)
    t = min(e, 5) * 5
    if e > 5:
        t += min(e - 5, 5) * 4
    if e > 10:
        t += min(e - 10, 10) * 3
    if e > 20:
        t += (e - 20) * 2
    return t


def mastery(level) -> float:
    return MASTERY_BASE ** max(0, level - MASTERY_ANCHOR)


def empire_pct(power) -> float:
    power = power or 0
    return 100 * power / (power + EMPIRE_H) if power > 0 else 0.0


def _g(inp, k):
    v = inp.get(k)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def craftron_bonus(inp: dict, level=None) -> float:
    """The Craftron 3000's XP bonus %, as its setup dialog shows it."""
    level = _g(inp, "level") if level is None else level
    s = level + CAT_PCT * _g(inp, "cat") + _g(inp, "global") + _g(inp, "catalyst") + _g(inp, "xeno") + _g(inp, "tiles")
    s *= 1 + _g(inp, "empire") / 100
    if _g(inp, "tech") > 0:
        s *= 1 + _g(inp, "tech") / 100
    if inp.get("premium"):
        s *= 1 + PREMIUM_PCT / 100
    s *= 1 + module_boost(_g(inp, "craftron_level"), _g(inp, "craftron_tier"), _g(inp, "efficiency")) / 2000
    if inp.get("body"):
        s *= 1 + BODY_PCT / 100
    s *= 1 + math.floor(_g(inp, "forge") * FORGE_PCT) / 100
    s *= 1 + dungeon_bonus(_g(inp, "dungeon")) / 100
    s *= mastery(level)
    return round(s, 2)


def convert(scrap, bonus) -> int:
    return math.floor(scrap * (1 + bonus / 100))


def blueprint_xp(inp: dict, level=None) -> float:
    """Average Crafting XP of one blueprint craft."""
    level = _g(inp, "level") if level is None else level
    t = math.floor((BLUEPRINT_BASE_XP * (1 + _g(inp, "tech") / 100) + _g(inp, "bp_scrap")) * mastery(level))
    add = CAT_PCT * _g(inp, "cat") + _g(inp, "global") + (BODY_PCT if inp.get("body") else 0) \
        + dungeon_bonus(_g(inp, "dungeon")) + _g(inp, "xeno")
    n = t + t * add / 100
    n += n * (_g(inp, "tiles") + (PREMIUM_PCT if inp.get("premium") else 0)) / 100
    n *= 1 + FORGE_BURST * FORGE_PCT * _g(inp, "forge") / 100 / 100     # full +50%s plus the remainder as a chance
    if inp.get("starter"):
        n *= 1 + STARTER_PCT / 100
    n *= 1 + _g(inp, "catalyst") / 100
    return n


def plan(inp: dict, stepwise: bool = True) -> dict:
    """Levels the scrap buys: blueprints first (up to the count given), then the Craftron 3000 with the rest,
    converted one level at a time (stepwise) or all at once."""
    level = int(_g(inp, "level"))
    xp, need, scrap = float(_g(inp, "xp")), float(_g(inp, "target")), float(_g(inp, "scrap"))
    if need <= 0:
        return {"level": level, "gained": 0, "xp_total": 0, "scrap_left": scrap, "progress": 0, "xp": xp, "target": need}
    use_cr = inp.get("use_craftron", True)
    bp_left = min(int(_g(inp, "blueprints")), MAX_BLUEPRINTS)
    bp_scrap = _g(inp, "bp_scrap")
    start, total, bp_used = level, 0.0, 0

    def level_up():
        nonlocal xp, need, level
        while xp >= need and level - start < MAX_LEVELS:
            xp -= need; level += 1; need *= LEVEL_GROWTH

    while bp_left > 0 and scrap >= bp_scrap and level - start < MAX_LEVELS:
        g = blueprint_xp(inp, level)
        xp += g; total += g; scrap -= bp_scrap; bp_left -= 1; bp_used += 1
        level_up()
    if use_cr and scrap > 0:
        if not stepwise:
            g = convert(scrap, craftron_bonus(inp, level))
            xp += g; total += g; scrap = 0
            level_up()
        else:
            while scrap > 0 and level - start < MAX_LEVELS:
                mult = 1 + craftron_bonus(inp, level) / 100
                cost = math.ceil((need - xp) / mult)
                use = min(scrap, max(cost, 1))
                g = convert(use, mult * 100 - 100)
                xp += g; total += g; scrap -= use
                level_up()
    return {"level": level, "gained": level - start, "xp_total": total, "scrap_left": scrap,
            "progress": xp / need if need else 0, "xp": xp, "target": need, "blueprints_used": bp_used}


# ---------- current values from /public/user

def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _skill_val(v):
    if isinstance(v, dict):
        for k in ("level", "value", "points", "current"):
            if k in v:
                return _skill_val(v[k])
        return None
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return _num(v)


def _crafting_xp(levels: dict) -> tuple:
    if not isinstance(levels, dict):
        return None, None
    v = levels.get("crafting")
    if isinstance(v, dict):
        return _num(v.get("current_xp")), _num(v.get("target_xp"))
    cur = next((_num(x) for k, x in levels.items() if "craft" in k and "current" in k), None)
    tgt = next((_num(x) for k, x in levels.items() if "craft" in k and "target" in k), None)
    return cur, tgt


def _pet(user, name):
    return next(((s.get("pet") or {}).get("level") or 0 for s in user.get("pet_slots") or []
                 if isinstance(s, dict) and (s.get("pet") or {}).get("name") == name), 0)


def catalyst_crafting_xp(ship: dict) -> float:
    """Crafting XP catalysts on the ship: the crafting profile where one is set, else the default one."""
    total = 0.0
    for slot in SLOTS:
        cats = [c for c in (ship.get(slot) or {}).get("catalysts") or [] if isinstance(c, dict)]
        crafting = [c for c in cats if c.get("activity") == "crafting"]
        use = crafting or [c for c in cats if c.get("activity", "default") in (None, "default")]
        for c in use:
            if c.get("stat") != "crafting_xp":
                continue
            v = CATALYST_BASE * RARITY.get(c.get("rarity"), 1) * (c.get("range") or 0) / 100
            total += v * 0.5 if c.get("halved") else v
    return round(total, 2)


def prefill(user) -> dict:
    """The page's "current" values. Fields the API answer lacks are left out, so the page keeps its own."""
    if not isinstance(user, dict):
        return {}
    levels = user.get("levels") or {}
    skills = user.get("skills") if isinstance(user.get("skills"), dict) else {}
    out = {}
    lvl = _num(levels.get("crafting_level"))
    if lvl is not None:
        out["level"] = lvl
    cur, tgt = _crafting_xp(levels)
    if cur is not None:
        out["xp"] = cur
    if tgt is not None:
        out["target"] = tgt
    for m in user.get("materials") or []:
        if isinstance(m, dict) and str(m.get("name", "")).lower() == "metal scrap":
            out["scrap"] = _num(m.get("quantity")) or 0
    mods = (user.get("base") or {}).get("modules") or []
    cr = next((m for m in mods if isinstance(m, dict) and m.get("name") == "Craftron 3000"), None)
    if cr:
        out["craftron_level"] = cr.get("level") or 0
        out["craftron_tier"] = cr.get("tier") or 0
        out["craftron_unlocked"] = bool(cr.get("unlocked"))
    eff = _skill_val(skills.get("base_module_efficiency_boost"))
    if eff is not None:
        out["efficiency"] = eff
    tech = _skill_val(skills.get("crafting_base_xp_boost"))
    if tech is not None:
        out["tech"] = tech
    emp = user.get("empire") if isinstance(user.get("empire"), dict) else {}
    power = _num(emp.get("empirePower")) if _num(emp.get("empirePower")) is not None else _num(user.get("empirePower"))
    if power is not None:
        out["empire_power"] = power
        out["empire"] = round(empire_pct(power), 4)
    elif _num(emp.get("xpBonus")) is not None:
        out["empire"] = emp["xpBonus"]
    # Global XP boost the API reports (the bonus of the running tier, 0 when none).
    gb = next((g for g in user.get("globalBoosts") or [] if isinstance(g, dict) and str(g.get("name")).upper() == "XP"), None)
    if gb is not None:
        out["global"] = _num(gb.get("value")) or 0
    if user.get("pet_slots") is not None:
        out["cat"] = _pet(user, "Cat")
    base = user.get("base") or {}
    if "bodyBonus" in base or "bodyType" in base:
        out["body_type"] = str(base.get("bodyType") or "")
        out["body"] = base.get("bodyBonus") == "crafting"
    if "premium" in user:
        out["premium"] = bool(user.get("premium"))
    cb = user.get("companionBonuses")
    if isinstance(cb, dict):
        out["xeno"] = round(_num(cb.get("crafting_xp")) or 0, 2)
    if isinstance(user.get("battlefield"), list):
        out["tiles"] = sum(_num(((t or {}).get("rewards") or {}).get("amount")) or 0 for t in user["battlefield"]
                           if ((t or {}).get("rewards") or {}).get("bonus") == "crafting")
        out["tile_list"] = [_num(((t or {}).get("rewards") or {}).get("amount")) or 0 for t in user["battlefield"]
                            if ((t or {}).get("rewards") or {}).get("bonus") == "crafting"]
        out["tiles_count"] = len(out["tile_list"])
    if user.get("ship"):
        out["catalyst"] = catalyst_crafting_xp(user.get("ship") or {})
    sq = user.get("squadron")
    if isinstance(sq, dict):
        out["forge"] = next((b.get("level") or 0 for b in sq.get("buildings") or []
                             if isinstance(b, dict) and b.get("name") == "Forge"), 0)
        out["dungeon"] = (((sq.get("dungeons") or {}).get("statistics") or {}).get("craftingRuns") or {}).get("highest") or 0
    return out


class CraftLevelsAddon(Addon):
    name = "craft_levels"
    tab = "craftlevels"

    def fresh(self):
        return [{"label": "Account", "route": "/public/user", "max_age": 3 * 3600}]

    def __init__(self):
        self.reader = None

    def start(self, ctx):
        self.reader = ctx.reader

    def handle_get(self, path, query):
        if path != "/api/craft-levels":
            return None
        api = getattr(self.reader, "api", None)
        at, user = api.user() if api else (None, None)
        body = {"at": at, "current": prefill(user)}
        return json.dumps(body, default=str).encode(), "application/json", 200

    def page(self):
        return PANEL.read_text(encoding="utf-8")
