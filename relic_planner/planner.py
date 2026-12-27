"""Rank the solo dungeon entrances you can see by expected relics, or by one of the Dungeon Powers."""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import formulas as F
from .powers import for_run
from .relic_model import RelicModel
from .sim import RunResult, block_chance_runs, simulate_run

POWERUP_NAMES = {None: "none", "lifeRestore": "Life Restore", "dungeonStrength": "Dungeon Strength",
                 "blockChance": "Block Chance"}


# What the ranking can put first: relics, one Dungeon Power, or all four Dungeon Powers together.
PRIORITIES = ("relics", "obsidian", "ivory", "iron", "onyx", "powers")


def priority(by: str | None) -> str:
    return by if by in PRIORITIES else "relics"


def score(run: RunResult, dungeon: dict, model: RelicModel, by: str = "relics") -> float:
    """How much of ``by`` a run pays: relics, one Dungeon Power, or all four together."""
    if by == "relics":
        return model.predict(run, dungeon.get("reward_modifier") or 0)
    pw = for_run(run, dungeon, model.reward_boost)
    return float(sum(pw.values()) if by == "powers" else pw[by])


# Power-Ups the simulator can model. Block Chance is random, so it is planned at its average.
MODELLED_POWERUPS = ("lifeRestore", "dungeonStrength", "blockChance")
LIKELY = 0.8          # share of Block Chance runs that end inside the range shown


def powerup(name: str | None) -> str | None:
    return name if name in MODELLED_POWERUPS else None


def likely_range(stats: dict, dungeon: dict, model: RelicModel, start_level: int) -> dict:
    """Where a run with Block Chance likely ends: the middle LIKELY of all outcomes."""
    runs = block_chance_runs(stats, dungeon, start_level)
    tail, total, low, high = (1 - LIKELY) / 2, 0.0, None, runs[-1][0]
    for levels, chance in runs:
        total += chance
        if low is None and total > tail:
            low = levels
        if total >= 1 - tail:
            high = levels
            break
    low = high if low is None else low

    def pay(levels):
        return round(model.predict(RunResult(start_level, levels), dungeon.get("reward_modifier") or 0))
    return {"relics": [pay(low), pay(high)], "top": [max(low, default=0), max(high, default=0)]}


@dataclass
class Pick:
    """One entrance; relics, value and run are with the Power-Up you use (``using``, none by default).
    powerup is the best one for ``by``; its gain_from_powerup and using_gain are over a run without
    one, in ``by`` (relics or Dungeon Powers)."""
    dungeon: dict
    run: RunResult
    relics: float
    powerup: str | None
    gain_from_powerup: float
    access: str           # "here", "voyager", "travel"
    already_ran: bool
    expires_in: float | None   # seconds
    options: dict = None       # powerup -> (relics, RunResult), "none" key for no Power-Up
    too_far: bool = False      # outside the travel limits you set
    value: float = 0.0         # what the ranking sorts on: relics, or the Dungeon Power(s) chosen
    by: str = "relics"
    using: str | None = None
    using_gain: float = 0.0

    @property
    def usable(self) -> bool:
        return not self.already_ran and (self.expires_in is None or self.expires_in > 0)

    @property
    def dist_here(self):
        return self.dungeon.get("dist_here")

    @property
    def dist_station(self):
        return self.dungeon.get("dist_station")


def within_reach(d: dict, access: str, max_here: float | None, max_station: float | None) -> bool:
    """No travel needed, or close enough by either route: from where you are, or from your nearest station."""
    if access != "travel" or (max_here is None and max_station is None):
        return True
    here, st = d.get("dist_here"), d.get("dist_station")
    ok_here = max_here is not None and here is not None and here <= max_here
    ok_station = max_station is not None and st is not None and st <= max_station
    unknown = (max_here is None or here is None) and (max_station is None or st is None)
    return ok_here or ok_station or unknown


def _access(d: dict) -> str:
    if d.get("in_current_system"):
        return "here"
    if d.get("voyager_access"):
        return "voyager"
    return "travel"


def evaluate(stats: dict, dungeons: list[dict], model: RelicModel, start_level: int,
             powerups_owned: dict | None = None, now: float | None = None,
             max_here: float | None = None, max_station: float | None = None,
             by: str = "relics", using: str | None = None) -> list[Pick]:
    """Every entrance, best first by ``by``: relics (default), obsidian, ivory, iron, onyx or powers (all four).
    ``using`` is the Power-Up every run is planned with."""
    now = time.time() if now is None else now
    by, using = priority(by), powerup(using)
    picks = []
    for d in dungeons:
        rm = d.get("reward_modifier") or 0
        base_run = simulate_run(stats, d, start_level, None)
        base = model.predict(base_run, rm)
        base_v = base if by == "relics" else score(base_run, d, model, by)
        best = (base_v, None, base_run)
        opts, values = {None: (base, base_run)}, {None: base_v}
        for pu in MODELLED_POWERUPS:
            r = simulate_run(stats, d, start_level, pu)
            v = model.predict(r, rm)
            opts[pu] = (v, r)
            w = values[pu] = v if by == "relics" else score(r, d, model, by)
            if w > best[0] + 1e-9:
                best = (w, pu, r)
        closes = d.get("closesAt")
        picks.append(Pick(dungeon=d, run=opts[using][1], relics=opts[using][0], powerup=best[1],
                          gain_from_powerup=best[0] - base_v, access=_access(d),
                          already_ran=bool(d.get("already_ran")),
                          expires_in=(closes - now) if closes else None, options=opts,
                          too_far=not within_reach(d, _access(d), max_here, max_station),
                          value=values[using], by=by, using=using, using_gain=values[using] - base_v))
    # Usable first, then most of what you chose (relics break ties when it is a Dungeon Power);
    # entrances you can enter without travelling win ties.
    order = {"here": 0, "voyager": 1, "travel": 2}
    picks.sort(key=lambda p: (not p.usable, p.too_far, -round(p.value, 6), -round(p.relics, 6), order[p.access]))
    return picks


def todays_plan(picks: list[Pick], runs_left: int, avoid_travel: bool = False,
                powerups_owned: dict | None = None) -> list[Pick]:
    """Best entrances for the runs left."""
    pool = [p for p in picks if p.usable and not p.too_far and (p.access != "travel" or not avoid_travel)]
    return pool[:max(0, runs_left)]


@dataclass
class PlanStep:
    pick: Pick
    start_level: int
    next_start: int        # start level of the run after this one (estimate)


RECENT_CLEARS_KEPT = 6


def next_clears(recent: list[int] | None, highest_reached: int) -> list[int]:
    """Recent clears after a run: the game keeps the last 6, the new clear included."""
    return (list(recent or []) + [highest_reached])[-RECENT_CLEARS_KEPT:]


def sequential_plan(stats: dict, dungeons: list[dict], model: RelicModel, runs_left: int,
                    powerups_owned: dict | None = None, now: float | None = None,
                    max_here: float | None = None, max_station: float | None = None,
                    avoid_travel: bool = False, only: set | None = None, by: str = "relics",
                    using: str | None = None) -> list[PlanStep]:
    """Today's runs in order, each at the start level it will have, best first by ``by``.
    ``only`` limits it to picked entrances, ``using`` is the Power-Up used on each."""
    recent = list(stats.get("recent_clears") or [])
    highest = stats.get("highest_cleared") or 0
    used: set = set()
    steps: list[PlanStep] = []
    for _ in range(max(0, runs_left)):
        start = F.starting_level(recent, highest)
        picks = evaluate(stats, [d for d in dungeons if id(d) not in used], model, start, None, now,
                         max_here, max_station, by=by, using=using)
        if only is not None:
            pool = [p for p in picks if p.usable and p.dungeon.get("_id") in only]
        else:
            pool = [p for p in picks if p.usable and not p.too_far and (p.access != "travel" or not avoid_travel)]
        if not pool:
            break
        best = pool[0]
        used.add(id(best.dungeon))
        if best.run.highest_cleared:
            recent = next_clears(recent, best.run.highest_cleared)
            highest = max(highest, best.run.highest_cleared)
        steps.append(PlanStep(best, start, F.starting_level(recent, highest)))
    return steps
