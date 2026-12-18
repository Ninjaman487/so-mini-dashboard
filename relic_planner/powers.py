"""Dungeon Powers a run pays (Obsidian, Ivory, Iron, Onyx).

Measured from your logs (every level exact): each room you clear pays
floor(0.22 x level x (1 + boost% / 100)) of its power, where boost% is your Dungeon Reward Boost.
Battle and boss rooms pay Obsidian, gather Ivory, craft Iron, explore Onyx. The entrance's Reward
Bonus does not change it. Rooms cleared on the level you fail still pay.
"""
from __future__ import annotations

import math

from .sim import RunResult

POWER_PER_LEVEL = 0.22
ROOM_POWER = {"battle": "obsidian", "boss": "obsidian", "gather": "ivory", "craft": "iron", "explore": "onyx"}
ORDER = ("obsidian", "ivory", "iron", "onyx")


def per_room(level: int, reward_boost: float = 0) -> int:
    return math.floor(POWER_PER_LEVEL * level * (1 + (reward_boost or 0) / 100))


def for_run(run: RunResult, dungeon: dict, reward_boost: float = 0) -> dict[str, int]:
    out = dict.fromkeys(ORDER, 0)
    rooms = [s.get("type") for s in dungeon.get("steps") or [] if s.get("type") in ROOM_POWER]
    for lv in run.levels_cleared:
        for r in rooms:
            out[ROOM_POWER[r]] += per_room(lv, reward_boost)
    if run.failed_level:
        for r in run.failed_cleared_types:
            if r in ROOM_POWER:
                out[ROOM_POWER[r]] += per_room(run.failed_level, reward_boost)
    return out


def check_logs(logs: list[dict], reward_boost: float = 0) -> tuple[int, int]:
    """(levels matched, levels checked) of the power formula against your logged runs, each at the
    Dungeon Reward Boost its relics show it was made with."""
    from .relic_model import log_levels, row_boost
    keys = {p: f"{p}_power" for p in ORDER}
    ok = n = 0
    for row in logs or []:
        b = row_boost(row, reward_boost) or 0
        for lv in log_levels(row):
            got = lv.get("rewards") or {}
            if not all(k in got for k in keys.values()):
                continue
            want = dict.fromkeys(ORDER, 0)
            for s in lv.get("steps") or []:
                if s.get("status") == "cleared" and s.get("type") in ROOM_POWER:
                    want[ROOM_POWER[s["type"]]] += per_room(lv["level"], b)
            n += 1
            ok += all(got[keys[p]] == want[p] for p in ORDER)
    return ok, n
