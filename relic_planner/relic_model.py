"""How many relics a run pays."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .sim import RunResult

RELICS_PER_LEVEL = 2.2


def relics_for_level(level: int, reward_modifier: float, reward_boost: float = 0) -> int:
    """Relics for one cleared level. The Dungeon Reward Boost skill is taken to add to the
    entrance's reward bonus (not yet confirmed by a logged run)."""
    return math.floor(RELICS_PER_LEVEL * level * (1 + ((reward_modifier or 0) + (reward_boost or 0)) / 100))


@dataclass
class RelicModel:
    checked: int = 0      # logged levels compared against the formula
    matched: int = 0
    fitted: bool = True   # the numbers are real relic counts
    reward_boost: float = 0   # Dungeon Reward Boost skill, %
    boost_checked: int = 0    # logged levels whose relics only match with the boost applied

    def predict(self, run: RunResult, reward_modifier: float) -> float:
        return float(sum(relics_for_level(lv, reward_modifier, self.reward_boost) for lv in run.levels_cleared))

    def describe(self) -> str:
        if not self.checked:
            return "Relic formula: not checked (no logs)."
        if self.matched == self.checked:
            out = f"Relic formula: {self.checked}/{self.checked} levels exact."
            if self.reward_boost and not self.boost_checked:
                out += f" Dungeon Reward Boost +{self.reward_boost:g}% not seen in a log yet."
            return out
        return f"Warning: relic formula {self.matched}/{self.checked} levels exact. The game may have changed."


def log_levels(row: dict) -> list[dict]:
    """The per-level entries of one solo log row (each has level, steps and rewards)."""
    return [x for x in row.get("steps") or [] if isinstance(x, dict) and "level" in x]


def check_logs(logs: list[dict], reward_boost: float = 0) -> RelicModel:
    """Each logged level against the formula, with your current reward boost or none
    (older runs were made before you had it)."""
    m = RelicModel(reward_boost=reward_boost or 0)
    for row in logs or []:
        rm = row.get("reward_modifier") or 0
        for lv in log_levels(row):
            got = (lv.get("rewards") or {}).get("dungeon_relics")
            boss = [s for s in lv.get("steps") or [] if s.get("type") == "boss"]
            if got is None or not boss:
                continue
            cleared = boss[0].get("status") == "cleared"
            plain = relics_for_level(lv["level"], rm) if cleared else 0
            boosted = relics_for_level(lv["level"], rm, m.reward_boost) if cleared else 0
            m.checked += 1
            m.matched += int(got in (plain, boosted))
            m.boost_checked += int(got == boosted != plain)
    return m


def fit(logs: list[dict], reward_boost: float = 0) -> RelicModel:
    return check_logs(logs, reward_boost)
