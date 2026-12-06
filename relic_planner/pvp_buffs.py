"""PvP Battlefield tile bonuses to dungeon stats, for showing on the Dungeons tab.

From the 2.1.0 client (Dungeon Setup) and the Dungeon Formulas wiki: each stat gets the tiles your
squadron holds of that activity plus every Dungeon tile (the Global Dungeon Boost), added together:
base stat x (1 + (activity% + dungeon%) / 100). Battling covers damage and HP (battle and boss rooms).

These count in Squad Dungeons only. Solo runs ignore them: checked against 14 solo replays made while
the squadron held Battling, Gathering and Exploring tiles, whose base damage, gather and explore all
match the formula without them. So nothing here changes the relic plan.

Two sources:
  * the game API's /public/user ``battlefield`` (your squadron's held tiles: rewards.bonus, rewards.amount);
  * a Battlefield map read (tiles with rewards.boostType, rewards.boostPercentage, occupiedBy.squadronId).
"""
from __future__ import annotations

ACTIVITIES = ("battling", "gathering", "crafting", "exploring")
TYPES = ACTIVITIES + ("dungeon",)


def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def totals_from_user(user: dict | None) -> dict | None:
    """Held tile bonuses by type from /public/user, or None when the answer has no ``battlefield``."""
    rows = (user or {}).get("battlefield") if isinstance(user, dict) else None
    if not isinstance(rows, list):
        return None
    out = dict.fromkeys(TYPES, 0.0)
    out["tiles"] = 0
    for t in rows:
        rw = (t or {}).get("rewards") or {}
        kind = rw.get("bonus") or rw.get("boostType")
        if kind in out and kind != "tiles":
            out[kind] += _num(rw.get("amount") if rw.get("amount") is not None else rw.get("boostPercentage"))
            out["tiles"] += 1
    return out


def _holder(tile: dict):
    sq = ((tile or {}).get("occupiedBy") or {}).get("squadronId")
    return str(sq.get("_id")) if isinstance(sq, dict) else (str(sq) if sq else None)


def totals_from_map(tiles, squadron_id) -> dict | None:
    """Held tile bonuses by type from a Battlefield map read, for one squadron."""
    if not squadron_id or not isinstance(tiles, list):
        return None
    out = dict.fromkeys(TYPES, 0.0)
    out["tiles"] = 0
    for t in tiles:
        if _holder(t) != str(squadron_id):
            continue
        rw = (t or {}).get("rewards") or {}
        kind = rw.get("boostType")
        if kind in TYPES:
            out[kind] += _num(rw.get("boostPercentage"))
            out["tiles"] += 1
    return out


def summary(totals: dict | None, source: str | None = None, at: float | None = None) -> dict | None:
    """What the Dungeons tab shows: % per dungeon stat, and that it counts in Squad Dungeons only."""
    if totals is None:
        return None
    dungeon = totals.get("dungeon") or 0
    return {"tiles": int(totals.get("tiles") or 0), "dungeon": dungeon,
            "by_type": {k: totals.get(k) or 0 for k in ACTIVITIES},
            "stats": {k: (totals.get(k) or 0) + dungeon for k in ACTIVITIES},
            "solo": False, "squad": True, "source": source, "at": at}


def from_user(user: dict | None, at: float | None = None) -> dict | None:
    return summary(totals_from_user(user), "game API", at)
