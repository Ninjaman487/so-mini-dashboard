"""Solo dungeon simulator."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import formulas as F

MAX_STREAK_LEVELS = 300



def _rad_round(r: int) -> bool:
    return r > 1 and (r - 1) % F.RAD_EVERY == 0

POWERUPS = (None, "lifeRestore", "dungeonStrength", "blockChance")
BLOCK_CHANCE = 0.25   # Block Chance: about 1 enemy hit in 4 does no damage (measured from runs); the average is used


def simulate_level(stats: dict, dungeon: dict, powerup: str | None = None,
                   level: int | None = None, start_hp: int | None = None) -> dict:
    """One level. Same result shape as a solo dungeon replay."""
    damage = stats.get("damage") or 0
    hp = stats.get("hp") or 0
    gather, craft, explore = stats.get("gather") or 0, stats.get("craft") or 0, stats.get("explore") or 0
    rad = stats.get("radiationProt") or {}
    weak = stats.get("weakness") or {}
    steps = dungeon.get("steps") or []
    boss_weak = dungeon.get("boss_weakness")
    w = level if level is not None else (dungeon.get("level") or 1)
    T = F.difficulty_factor(dungeon.get("difficulty_modifier") or 0)
    need = F.protection_needed(w)

    dmg, max_hp = damage, hp
    cur = hp if start_hp is None else start_hp
    fails, ended, reason, out = 0, False, None, []

    for st in steps:
        kind = st.get("type")
        idx = st.get("step")
        if ended:
            out.append({"stepIndex": idx, "type": kind, "status": "skipped", "ticks_used": 0,
                        "hp_remaining": cur, "failure_reason": None})
            continue
        if kind == "prefight":
            if powerup == "lifeRestore":
                cur = math.floor(max_hp / 2) if cur == 0 else min(max_hp, cur + math.floor(max_hp / 2))
            elif powerup == "dungeonStrength":
                dmg = math.floor(dmg * 1.1)
                max_hp = math.floor(max_hp * 1.1)
                cur = min(max_hp, cur + math.floor(max_hp * 0.1))
            out.append({"stepIndex": idx, "type": "prefight", "status": "cleared", "ticks_used": 0,
                        "hp_remaining": cur, "failure_reason": None})
        elif kind in ("battle", "boss"):
            mult = 1.25 if kind == "boss" else 1
            enemy = math.floor(F.boss_hp(w) * mult * T)
            hit = math.floor(F.boss_dmg(w) * mult * T)
            if powerup == "blockChance":
                hit = math.floor(hit * (1 - BLOCK_CHANCE))
            mine = math.floor(dmg * (1 + (weak.get(boss_weak, 0) or 0) / 100))
            radd = F.radiation_damage(max_hp, kind, rad, need)
            r = 0
            while enemy > 0 and cur > 0 and r < F.MAX_ROUNDS:
                r += 1
                # Server order: the enemy hits, then you (only if still alive), then radiation.
                cur = max(0, cur - hit)
                if cur <= 0:
                    break
                enemy = max(0, enemy - mine)
                if _rad_round(r):
                    cur = max(0, cur - radd)
            ok = enemy == 0
            why = None if ok else ("player_died" if cur <= 0 else "boss_survived")
            out.append({"stepIndex": idx, "type": kind, "status": "cleared" if ok else "failed",
                        "ticks_used": r, "hp_remaining": cur, "boss_hp_remaining": enemy,
                        "failure_reason": why})
            if not ok:
                if kind == "boss":
                    ended, reason = True, "boss_failed"
                elif cur <= 0:
                    ended, reason = True, "player_died"
                else:
                    fails += 1
                    if fails >= F.MAX_FAILS:
                        ended, reason = True, "too_many_fails"
        else:
            have = {"gather": gather, "craft": craft, "explore": explore}.get(kind, 0)
            node = F.server_node_amount
            target = math.floor({"gather": node, "craft": F.craft_amount,
                                 "explore": F.explore_amount}.get(kind, node)(w) * T)
            radd = F.radiation_damage(max_hp, kind, rad, need)
            done, r = 0, 0
            while done < target and cur > 0 and r < F.MAX_ROUNDS:
                r += 1
                done += have
                if _rad_round(r):
                    cur = max(0, cur - radd)
            ok = done >= target
            why = None if ok else ("player_died" if cur <= 0 else "stat_too_low")
            out.append({"stepIndex": idx, "type": kind, "status": "cleared" if ok else "failed",
                        "ticks_used": r, "hp_remaining": cur, "stat_value": have, "target": target,
                        "ticks_needed": math.ceil(target / have) if have else None,
                        "failure_reason": why})
            if not ok:
                if cur <= 0:
                    ended, reason = True, "player_died"
                else:
                    fails += 1
                    if fails >= F.MAX_FAILS:
                        ended, reason = True, "too_many_fails"

    cleared = sum(1 for s in out if s["status"] == "cleared")
    weak_stats = [s["type"] for s in out if s["status"] == "failed" and s["failure_reason"] == "stat_too_low"]
    return {"steps": out, "steps_cleared": cleared, "terminated_early": ended,
            "termination_reason": reason, "weak_stats": weak_stats}


@dataclass
class RunResult:
    start_level: int
    levels_cleared: list[int] = field(default_factory=list)   # every level whose boss died
    failed_level: int | None = None                           # level the run ended on
    failed_rooms_cleared: int = 0                             # rooms cleared on that level
    failed_cleared_types: list[str] = field(default_factory=list)   # their room types
    rooms_per_level: int = 0
    end_reason: str | None = None
    weak_stats: list[str] = field(default_factory=list)
    capped: bool = False

    @property
    def highest_cleared(self) -> int:
        return max(self.levels_cleared) if self.levels_cleared else 0


def _boss_cleared(res: dict) -> tuple[bool, int]:
    for s in res["steps"]:
        if s["type"] == "boss":
            return s["status"] == "cleared", s["ticks_used"]
    # No boss room: count a clean level as cleared.
    return not res["terminated_early"], F.MAX_ROUNDS


def boss_win_chance(stats: dict, dungeon: dict, level: int) -> tuple[float, int]:
    """(chance to clear ``level`` with Block Chance, boss rounds it takes). Each boss hit has a
    BLOCK_CHANCE chance to do nothing, so this adds up every order the blocks can come in."""
    res = simulate_level(stats, dungeon, None, level)
    hp, rooms = stats.get("hp") or 0, res["steps"]
    k = next((i for i, s in enumerate(rooms) if s["type"] == "boss"), None)
    if k is None or rooms[k]["status"] == "skipped":
        ok, rounds = _boss_cleared(res)
        return (1.0 if ok else 0.0), rounds
    if k:
        hp = rooms[k - 1]["hp_remaining"]
    T = F.difficulty_factor(dungeon.get("difficulty_modifier") or 0)
    enemy, hit = math.floor(F.boss_hp(level) * 1.25 * T), math.floor(F.boss_dmg(level) * 1.25 * T)
    weak = (stats.get("weakness") or {}).get(dungeon.get("boss_weakness"), 0) or 0
    mine = math.floor((stats.get("damage") or 0) * (1 + weak / 100))
    rounds = math.ceil(enemy / mine) if mine > 0 else F.MAX_ROUNDS + 1
    if rounds > F.MAX_ROUNDS:
        return 0.0, F.MAX_ROUNDS
    radd = F.radiation_damage(stats.get("hp") or 0, "boss", stats.get("radiationProt") or {}, F.protection_needed(level))
    alive = {hp: 1.0}                       # HP left -> chance of it
    for r in range(1, rounds + 1):
        after: dict[int, float] = {}
        rad = radd if _rad_round(r) and r < rounds else 0       # the boss is dead before the last round's
        for cur, p in alive.items():
            for left, q in ((cur - rad, BLOCK_CHANCE), (cur - hit - rad, 1 - BLOCK_CHANCE)):
                if left > 0:
                    after[left] = after.get(left, 0.0) + p * q
        alive = after
    return sum(alive.values()), rounds


def block_chance_runs(stats: dict, dungeon: dict, start_level: int) -> list[tuple[list[int], float]]:
    """Every way a run with Block Chance can end: (levels cleared, chance), fewest levels first."""
    out, levels, reach, level = [], [], 1.0, start_level
    for _ in range(MAX_STREAK_LEVELS):
        win, rounds = boss_win_chance(stats, dungeon, level)
        if win < 1:
            out.append((list(levels), reach * (1 - win)))
        reach *= win
        if reach < 1e-6:
            return out
        levels.append(level)
        level += F.streak_increment(rounds) if start_level == 1 else 1
    return out + [(list(levels), reach)]


def simulate_run(stats: dict, dungeon: dict, start_level: int, powerup: str | None = None) -> RunResult:
    run = RunResult(start_level=start_level,
                    rooms_per_level=sum(1 for s in dungeon.get("steps") or [] if s.get("type") != "prefight"))
    level = start_level
    for _ in range(MAX_STREAK_LEVELS):
        res = simulate_level(stats, dungeon, powerup, level)
        ok, boss_rounds = _boss_cleared(res)
        if not ok:
            run.failed_level = level
            run.failed_cleared_types = [s["type"] for s in res["steps"]
                                        if s["status"] == "cleared" and s["type"] != "prefight"]
            run.failed_rooms_cleared = sum(1 for s in res["steps"]
                                           if s["status"] == "cleared" and s["type"] != "prefight")
            run.end_reason = res["termination_reason"]
            run.weak_stats = res["weak_stats"]
            return run
        run.levels_cleared.append(level)
        level += F.streak_increment(boss_rounds) if start_level == 1 else 1
    run.capped = True
    run.end_reason = "level_cap"
    return run
