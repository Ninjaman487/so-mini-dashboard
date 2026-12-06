"""How many relics a run pays.

Measured from your solo dungeon logs (every cleared level exact): each level you clear pays
floor(2.2 x level x (1 + reward% / 100) x (1 + boost% / 100)) relics, where reward% is the
entrance's Reward Bonus and boost% your Dungeon Reward Boost (a Technology skill, +1% per level).
The boost multiplies; it does not add to the Reward Bonus. The level you fail pays nothing, and the
number of rooms and the difficulty modifier make no difference.

Not counted, because the logs show they don't apply to solo runs: Premium's Global dungeon rewards
(+10%) and PvP Battlefield tiles.

The game computes this on the server, so check_logs() re-tests it on every run of the planner and
says so if a game update changes it. The boost only goes up as you level the skill, so each logged
run is checked at the boost it was made with: the one value from 0 to your current boost that
matches its levels.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .sim import RunResult

RELICS_PER_LEVEL = 2.2


def relics_for_level(level: int, reward_modifier: float, reward_boost: float = 0) -> int:
    return math.floor(RELICS_PER_LEVEL * level * (1 + (reward_modifier or 0) / 100) * (1 + (reward_boost or 0) / 100))


@dataclass
class RelicModel:
    checked: int = 0      # logged levels compared against the formula
    matched: int = 0
    fitted: bool = True   # the numbers are real relic counts
    reward_boost: float = 0   # Dungeon Reward Boost skill, %
    boost_checked: int = 0    # logged levels that match only with your current boost applied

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


def _relic_points(row: dict) -> list[tuple[int, int, bool]]:
    """(level, relics, cleared) for each logged level of a run; a failed level pays 0."""
    out = []
    for lv in log_levels(row):
        got = (lv.get("rewards") or {}).get("dungeon_relics")
        boss = [s for s in lv.get("steps") or [] if s.get("type") == "boss"]
        if got is None or not boss:
            continue
        out.append((lv["level"], got, boss[0].get("status") == "cleared"))
    return out


def _boosts_to_try(current: float) -> list[float]:
    current = max(0.0, float(current or 0))
    out = [float(b) for b in range(0, int(current) + 1)]
    return out + [current] if current not in out else out


def row_boost(row: dict, current: float = 0) -> float | None:
    """The Dungeon Reward Boost a logged run was made with: the value from 0 to ``current`` whose
    relics match the most of its levels (the highest such value on a tie). None without relic data."""
    rm = row.get("reward_modifier") or 0
    pts = [(lv, got) for lv, got, cleared in _relic_points(row) if cleared]
    if not pts:
        return None
    best, best_n = None, -1
    for b in _boosts_to_try(current):
        n = sum(relics_for_level(lv, rm, b) == got for lv, got in pts)
        if n >= best_n:
            best, best_n = b, n
    return best


def check_logs(logs: list[dict], reward_boost: float = 0) -> RelicModel:
    """Each logged level against the formula, at the boost that run was made with."""
    m = RelicModel(reward_boost=reward_boost or 0)
    for row in logs or []:
        rm = row.get("reward_modifier") or 0
        b = row_boost(row, m.reward_boost) or 0
        for lv, got, cleared in _relic_points(row):
            want = relics_for_level(lv, rm, b) if cleared else 0
            m.checked += 1
            ok = got == want
            m.matched += int(ok)
            m.boost_checked += int(bool(ok and cleared and m.reward_boost and b == m.reward_boost
                                        and relics_for_level(lv, rm) != got))
    return m


def fit(logs: list[dict], reward_boost: float = 0) -> RelicModel:
    """Kept for callers of the earlier version."""
    return check_logs(logs, reward_boost)
