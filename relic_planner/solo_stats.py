"""Solo dungeon stats worked out from the game API's /user answer.

Computed the way a run uses them: no rounding until the end, then floored. Squadron battlefield
tile boosts are left out, as runs leave them out.

Gather is the figure a run actually uses: laser + probes, Technology drop rates, droids, Dog and
Dungeon Setup, floored. The game's Dungeons page shows more, because it also adds the bonuses the
Gathering page lists under Resources (squadron Amplifier, Reputation, squadron dungeon level, icy
base, Companions, Battlefield, Subscription and gathering-yield catalysts). Runs ignore those, as
logged runs show. That page figure is kept as page_gather.
"""
from __future__ import annotations

import math

WEAKNESS_TYPES = ("energy", "electromagnetic", "explosive", "incendiary", "kinetic", "chemical")
ACTIVITIES = ("battling", "gathering", "crafting", "exploring")
STAT_NAMES = ("damage", "hp", "gather", "craft", "explore")
SLOTS = ("weapon", "shield", "laser", "probes", "engine", "sensors")

RARITY = {"normal": 1, "uncommon": 1.5, "rare": 2, "unique": 2.5, "epic": 3, "legendary": 4}
CATALYST_BASE_GATHERING_YIELD = 10
AMPLIFIER_PER_LEVEL = 2          # spaceStationIncomeBoost
SUBSCRIPTION = 10                # premiumBonusMultiplier
ICY_BASE = 10


def _num(d, *path):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def skill_value(v) -> float | None:
    """A skill level from the API: a number, a numeric string, or an object with level/value."""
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
                return skill_value(v[k])
    return None


def reward_boost(user: dict | None) -> float | None:
    """Dungeon Reward Boost (Technology skill, %) from /user, or None when the answer doesn't have it."""
    sk = (user or {}).get("skills") if isinstance(user, dict) else None
    return skill_value(sk.get("dungeon_reward_boost")) if isinstance(sk, dict) else None


def _pet(user: dict, name: str) -> float:
    """1 + level/100 when the pet sits in a pet slot, else 1."""
    for s in user.get("pet_slots") or []:
        p = (s or {}).get("pet") or {}
        if p.get("name") == name and isinstance(p.get("level"), (int, float)):
            return 1 + p["level"] / 100
    return 1


def _setup(dn: dict, activity: str, short: str, skill) -> float | None:
    a = dn.get(activity) or {}
    boost, tier = _num(a, f"{short}_boost"), _num(a, f"{short}_tier")
    if boost is None or tier is None or skill is None:
        return None
    return (1 + boost / 100) * (1 + tier / 100) * (1 + skill / 100)


def dungeon_level_bonus(level: int) -> int:
    """Squadron dungeon bonus %: 5 per level up to 5, 4 up to 10, 3 up to 20, then 2."""
    t = min(level, 5) * 5
    if level > 5:
        t += min(level - 5, 5) * 4
    if level > 10:
        t += min(level - 10, 10) * 3
    if level > 20:
        t += (level - 20) * 2
    return t


def catalyst_bonus(ship: dict, stat: str, base: float) -> float:
    """Sum of one catalyst stat over the six ship parts (default profile), halved ones at half."""
    total = 0.0
    for slot in SLOTS:
        for c in (ship.get(slot) or {}).get("catalysts") or []:
            if (c or {}).get("stat") != stat or c.get("activity", "default") not in (None, "default"):
                continue
            v = base * RARITY.get(c.get("rarity"), 1) * (c.get("range") or 0) / 100
            total += v * 0.5 if c.get("halved") else v
    return total


def gathering_bonus(user: dict) -> float | None:
    """The Gathering page's Resources bonuses, in %, added together (Dog and Global boosts excluded)."""
    if not all(k in user for k in ("reputation", "companionBonuses", "battlefield", "premium")):
        return None
    sq = user.get("squadron") or {}
    amp = next((b.get("level") or 0 for b in sq.get("buildings") or [] if (b or {}).get("name") == "Amplifier"), 0)
    runs = _num(sq, "dungeons", "statistics", "gatheringRuns", "highest") or 0
    battlefield = sum(_num(t, "rewards", "amount") or 0 for t in user.get("battlefield") or []
                      if ((t or {}).get("rewards") or {}).get("bonus") == "gathering")
    return (amp * AMPLIFIER_PER_LEVEL
            + (_num(user, "reputation") or 0)
            + dungeon_level_bonus(int(runs))
            + (ICY_BASE if (user.get("base") or {}).get("bodyType") == "icy" else 0)
            + (_num(user, "companionBonuses", "gathering_yield") or 0)
            + battlefield
            + (SUBSCRIPTION if user.get("premium") else 0)
            + catalyst_bonus(user.get("ship") or {}, "gathering_yield", CATALYST_BASE_GATHERING_YIELD))


def _gather_exact(user: dict) -> float | None:
    ship, sk, dn = user.get("ship") or {}, user.get("skills") or {}, user.get("dungeons") or {}
    sk = sk if isinstance(sk, dict) else {}
    gather = _setup(dn, "gathering", "gather", skill_value(sk.get("dungeon_gather_boost")))
    drop = [skill_value(sk.get("gathering_rare_base_drop")), skill_value(sk.get("gathering_common_base_drop"))]
    laser, probes = _num(ship, "laser", "value"), _num(ship, "probes", "value")
    droids = user.get("droids")
    if not gather or None in drop or laser is None or probes is None or not isinstance(droids, list):
        return None
    return (laser + probes) * (1 + sum(drop) / 100) * len(droids) * _pet(user, "Dog") * gather


def run_gather(user: dict) -> int | None:
    """Gather per round in a solo run (no Gathering page bonuses)."""
    g = _gather_exact(user) if isinstance(user, dict) else None
    return None if g is None else math.floor(g)


def use_run_gather(stats: dict | None, user: dict | None) -> None:
    """Swap the Dungeons page's gather for the one a run uses, and add the reward boost.
    The page figure is kept as page_gather."""
    if not isinstance(stats, dict) or not isinstance(user, dict):
        return
    g = run_gather(user)
    if g is not None and stats.get("gather") is not None:
        stats.setdefault("page_gather", stats["gather"])
        stats["gather"] = g
    boost = reward_boost(user)
    if boost is not None:
        stats["reward_boost"] = boost


def _weakness(ship: dict) -> dict:
    out = dict.fromkeys(WEAKNESS_TYPES, 0)
    for slot in ("weapon", "shield"):
        part = ship.get(slot) or {}
        if part.get("anomaly"):
            for t in out:
                out[t] += 30
            continue
        hits = [str(b).lower() for b in part.get("bonuses") or [] if str(b).lower() in out]
        for t in hits:
            out[t] += 30 if len(hits) == 1 else 15
    return out


def solo_stats_from_user(user: dict) -> dict | None:
    """Solo dungeon stats shaped like the game's soloPlayerStats; None for a stat whose inputs are missing."""
    if not isinstance(user, dict):
        return None
    ship, sk, dn = user.get("ship") or {}, user.get("skills") or {}, user.get("dungeons") or {}
    sk = sk if isinstance(sk, dict) else {}
    if not ship or not sk or not dn:
        return None
    val = lambda slot: _num(ship, slot, "value")
    st = user.get("stats") or {}
    parts = [_num(st, k) for k in ("power", "precision", "evasion", "hull", "available")]
    sb = sum(parts) // 4 if None not in parts else None
    battle = _setup(dn, "battling", "battle", skill_value(sk.get("dungeon_battle_boost")))
    dragon = _pet(user, "Dragon")
    out = dict.fromkeys(STAT_NAMES)

    atk = [skill_value(sk.get("battling_weapon_boost")), skill_value(sk.get("battling_precision_boost"))]
    if sb is not None and battle and val("weapon") is not None and None not in atk:
        out["damage"] = math.floor((sb + val("weapon")) * (1 + sum(atk) / 100) * dragon * battle)
    dfn = [skill_value(sk.get("battling_evasion_boost")), skill_value(sk.get("battling_hull_boost"))]
    clones = user.get("clones")
    if sb is not None and battle and val("shield") is not None and None not in dfn and isinstance(clones, list):
        out["hp"] = math.floor((sb + val("shield")) * (1 + sum(dfn) / 100) * len(clones) * dragon * battle)

    explore = _setup(dn, "exploring", "explore", skill_value(sk.get("dungeon_explore_boost")))
    voy = skill_value(sk.get("voyager_reward_boost"))
    if explore and voy is not None and val("engine") is not None and val("sensors") is not None:
        out["explore"] = math.floor((val("engine") + val("sensors")) * (1 + 2 * voy / 100)
                                    * _pet(user, "Owl") * explore)

    craft = _setup(dn, "crafting", "craft", skill_value(sk.get("dungeon_craft_boost")))
    level, eff = _num(user, "levels", "crafting_level"), skill_value(sk.get("base_module_efficiency_boost"))
    values = [val(s) for s in SLOTS]
    mods = (user.get("base") or {}).get("modules")
    if craft and level is not None and eff is not None and None not in values and isinstance(mods, list):
        m = next((m for m in mods if m.get("name") == "Craftron 3000" and m.get("unlocked") and m.get("active")), None)
        # The game's module value: level x (1 + tier/100) x (1 + Module efficiency/100).
        craftron = (m.get("level") or 0) * (1 + (m.get("tier") or 0) / 100) * (1 + eff / 100) if m else 0
        out["craft"] = math.floor(level * (1 + sum(values) / 1e3) * (1 + craftron / 1e3)
                                  * _pet(user, "Cat") * craft)

    out["gather"] = run_gather(user)
    bonus = gathering_bonus(user)
    if out["gather"] is not None and bonus is not None:
        out["page_gather"] = _gather_exact(user) * (1 + bonus / 100)
    boost = reward_boost(user)
    if boost is not None:
        out["reward_boost"] = boost

    out["radiationProt"] = {a: (_num(dn, a, "radiation_prot") or 0) * 10 for a in ACTIVITIES}
    out["weakness"] = _weakness(ship)
    out["highest_cleared"] = _num(user, "statistics", "dungeonHighestLevel")
    return out


def complete(stats: dict | None) -> bool:
    """Whether worked-out stats have every stat the planner needs."""
    return bool(stats) and all(stats.get(k) is not None for k in STAT_NAMES)
