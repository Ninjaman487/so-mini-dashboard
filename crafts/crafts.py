"""Crafting tab: what a hypothetical craft is worth, and what an anomaly adds.

The page uses the game's crafting and Item Booster formulas and does the maths in the browser; this
file keeps a Python copy of the same formulas for the tests, and serves your current levels and
Item Booster from the game API.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from stellar_dashboard.addons import Addon

PANEL = Path(__file__).resolve().with_name("crafts_panel.html")
INCOME_PANEL = Path(__file__).resolve().with_name("income_panel.html")

RARITY = {"normal": 1, "uncommon": 1.1, "rare": 1.25, "unique": 1.5, "epic": 1.75, "legendary": 2}
# Which level becomes the item's level when it is crafted.
ITEM_LEVEL = {"weapon": "battling_level", "shield": "battling_level",
              "laser": "gathering_level", "probes": "gathering_level",
              "engine": "exploring_level", "sensors": "exploring_level"}
BASE = 10                       # base item value per level
ITEM_BOOST_COST = 300_000_000   # credits for an anomaly at 0% boost
RARE_CURRENCY_MULT = 50         # rare currency per slider step and crafting level


def dungeon_bonus(highest: int | None) -> int:
    """Crafting bonus % from the squadron's highest crafting dungeon run."""
    e = int(highest or 0)
    t = min(e, 5) * 5
    if e > 5:
        t += min(e - 5, 5) * 4
    if e > 10:
        t += min(e - 10, 10) * 3
    if e > 20:
        t += (e - 20) * 2
    return t


def craft_range(item_level, rarity="legendary", craft_level=0, cat=0, dungeon=0, squad=0,
                slider=-30, pvp=False, top_craft_level=None):
    """(min %, max %, min value, max value) of one craft, as the workbench shows them."""
    r = RARITY[rarity]
    top = top_craft_level if pvp else craft_level
    squad = 0 if pvp else squad
    max_pct = 30 + top + dungeon + squad
    min_pct = min(slider + cat + craft_level // 2 + dungeon + squad, max_pct)
    return (min_pct, max_pct, value_at(min_pct, item_level, rarity), value_at(max_pct, item_level, rarity))


def value_at(pct, item_level, rarity="legendary") -> int:
    return math.floor(BASE * (1 + pct / 100) * RARITY[rarity] * item_level)


def slider_cost(slider, craft_level, rarity="legendary", pvp=False) -> float:
    """Rare currency the minimum-roll slider costs."""
    return 0 if pvp else abs((30 + slider) * RARE_CURRENCY_MULT * craft_level * RARITY[rarity])


def module_boost(level, tier, efficiency) -> int:
    """Current Item Booster boost."""
    return math.floor(level * (1 + tier / 100) * (1 + efficiency / 100))


def with_anomaly(value, item_level, craft_level, boost) -> int:
    return math.ceil(value + BASE * item_level * 2 * ((30 + craft_level) / 100 + boost / 1000))


def anomaly_cost(boost) -> float:
    return ITEM_BOOST_COST * (1 + boost / 100)


def prefill(user: dict | None) -> dict:
    """The page's "current" values from /public/user."""
    if not isinstance(user, dict):
        return {}
    levels = user.get("levels") or {}
    skills = user.get("skills") or {}
    out = {k: levels.get(k) for k in ("battling_level", "gathering_level", "exploring_level", "crafting_level")}
    out["module_efficiency"] = skills.get("base_module_efficiency_boost") or 0
    cat = next((s.get("pet") for s in user.get("pet_slots") or []
                if isinstance(s, dict) and (s.get("pet") or {}).get("name") == "Cat"), None)
    out["cat_level"] = (cat or {}).get("level") or 0
    runs = (((user.get("squadron") or {}).get("dungeons") or {}).get("statistics") or {}).get("craftingRuns") or {}
    out["dungeon_highest"] = runs.get("highest") or 0
    out["dungeon_bonus"] = dungeon_bonus(out["dungeon_highest"])
    booster = next((m for m in (user.get("base") or {}).get("modules") or [] if m.get("name") == "Item booster"), None)
    if booster:
        out["booster"] = {"level": booster.get("level") or 0, "tier": booster.get("tier") or 0,
                          "unlocked": bool(booster.get("unlocked"))}
    items, seen = [], set()
    ship = user.get("ship") or {}
    for it in list(user.get("inventory") or []) + [v for v in ship.values() if isinstance(v, dict)]:
        if not isinstance(it, dict) or it.get("type") not in ITEM_LEVEL or "value" not in it:
            continue
        key = (it.get("type"), it.get("level"), it.get("rarity"), it.get("value"), it.get("anomaly"), it.get("pvp"))
        if key in seen:
            continue
        seen.add(key)
        items.append({k: it.get(k) for k in ("name", "type", "level", "rarity", "value", "anomaly", "pvp", "crafted", "bonuses")})
    out["items"] = items
    voy = user.get("voyager") or {}
    owl = next((s.get("pet") for s in user.get("pet_slots") or []
                if isinstance(s, dict) and (s.get("pet") or {}).get("name") == "Owl"), None)
    out["voyager"] = {"reward_bonus": voy.get("reward_bonus") or 0,
                      "tech": 2 * (skills.get("voyager_reward_boost") or 0),   # 2 × skill level, as a %
                      "owl": (owl or {}).get("level") or 0,
                      "premium": bool(user.get("premium"))}
    out["equipped"] = {k: {f: v.get(f) for f in ("name", "type", "level", "rarity", "value", "anomaly", "pvp", "crafted", "bonuses")}
                       for k, v in ship.items() if isinstance(v, dict) and "value" in v}
    return out


RANKINGS_EVERY = 6 * 3600      # the #1 Crafting level changes slowly; at most 4 of the day's 50 ranking calls


def crafting_ranking_key(body) -> str | None:
    """Key of the players' Crafting level ranking in /public/rankings (what Enhanced crafts use)."""
    rows = body.get("rankings") if isinstance(body, dict) else None
    rows = [r for r in rows if isinstance(r, dict) and r.get("key") and r.get("scope") != "squadron"] \
        if isinstance(rows, list) else []
    for r in rows:
        if str(r["key"]).lower() == "crafting":
            return str(r["key"])
    text = lambda r: f"{r.get('key')} {r.get('title')}".lower()
    for r in rows:
        if "crafting" in text(r) and "level" in text(r):
            return str(r["key"])
    for r in rows:
        t = text(r)
        if "crafting" in t and not any(w in t for w in ("dungeon", "squad", "xp", "run")):
            return str(r["key"])
    return None


def top_crafting(api) -> dict:
    """#1 Crafting level from the rankings API: {"level", "user", "at"}, or {} until it has been read."""
    if not api:
        return {}
    api.want("/public/rankings", 86400)
    key = crafting_ranking_key(api.get("/public/rankings")[1])
    if not key:
        return {}
    ep = f"/public/rankings/{key}"
    api.want(ep, RANKINGS_EVERY)
    at, body = api.get(ep)
    rows = body.get("results") if isinstance(body, dict) else None
    first = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    level = (first.get("value") or {}).get("magnitude1") if first else None
    return {"level": level, "user": first.get("user"), "at": at, "key": key} if level is not None else {}


class CraftsAddon(Addon):
    name = "crafts"
    tab = "crafts"

    def fresh(self):
        return [{"label": "Account", "route": "/public/user", "max_age": 3 * 3600}]

    def __init__(self):
        self.reader = None

    def start(self, ctx):
        self.reader = ctx.reader
        try:
            top_crafting(getattr(self.reader, "api", None))   # ask for the ranking from the start
        except Exception:  # noqa: BLE001
            pass

    def handle_get(self, path, query):
        if path != "/api/crafts":
            return None
        api = getattr(self.reader, "api", None)
        at, user = api.user() if api else (None, None)
        current = prefill(user)
        try:
            current["top_crafting"] = top_crafting(api)
        except Exception:  # noqa: BLE001 - the tab still works without the ranking
            current["top_crafting"] = {}
        body = {"at": at, "current": current}
        return json.dumps(body, default=str).encode(), "application/json", 200

    def page(self):
        # The Income tab reads the Crafting tab's results, so it is added after it.
        return PANEL.read_text(encoding="utf-8") + INCOME_PANEL.read_text(encoding="utf-8")
