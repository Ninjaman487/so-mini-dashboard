"""Rank the solo dungeon entrances you can see by expected relics, or by one of the Dungeon Powers."""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import formulas as F
from .powers import for_run
from .relic_model import RelicModel
from .sim import RunResult, simulate_run

POWERUP_NAMES = {None: "none", "lifeRestore": "Life restore", "dungeonStrength": "Dungeon strength",
                 "blockChance": "Block chance"}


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


# Power-Ups the simulator can model. Block chance is not modelled, so it is never suggested.
MODELLED_POWERUPS = ("lifeRestore", "dungeonStrength")


@dataclass
class Pick:
    """One entrance; relics, value and run are without a Power-Up, powerup is the best one for ``by``
    and gain_from_powerup is in ``by`` (relics or Dungeon Powers)."""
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
             by: str = "relics") -> list[Pick]:
    """Every entrance, best first by ``by``: relics (default), obsidian, ivory, iron, onyx or powers (all four)."""
    now = time.time() if now is None else now
    by = priority(by)
    picks = []
    for d in dungeons:
        rm = d.get("reward_modifier") or 0
        base_run = simulate_run(stats, d, start_level, None)
        base = model.predict(base_run, rm)
        base_v = base if by == "relics" else score(base_run, d, model, by)
        best = (base_v, None, base_run)
        opts = {None: (base, base_run)}
        for pu in MODELLED_POWERUPS:
            r = simulate_run(stats, d, start_level, pu)
            v = model.predict(r, rm)
            opts[pu] = (v, r)
            w = v if by == "relics" else score(r, d, model, by)
            if w > best[0] + 1e-9:
                best = (w, pu, r)
        closes = d.get("closesAt")
        picks.append(Pick(dungeon=d, run=base_run, relics=base, powerup=best[1],
                          gain_from_powerup=best[0] - base_v, access=_access(d),
                          already_ran=bool(d.get("already_ran")),
                          expires_in=(closes - now) if closes else None, options=opts,
                          too_far=not within_reach(d, _access(d), max_here, max_station),
                          value=base_v, by=by))
    # Usable first, then most of what you chose (relics break ties when it is a Dungeon Power);
    # entrances you can enter without travelling win ties.
    order = {"here": 0, "voyager": 1, "travel": 2}
    picks.sort(key=lambda p: (not p.usable, p.too_far, -round(p.value, 6), -round(p.relics, 6), order[p.access]))
    return picks


def todays_plan(picks: list[Pick], runs_left: int, avoid_travel: bool = False,
                powerups_owned: dict | None = None) -> list[Pick]:
    """Best entrances for the runs left, ranked without Power-Ups."""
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


PLAN_CANDIDATES = 6   # best entrances at each start level tried in every order


def sequential_plan(stats: dict, dungeons: list[dict], model: RelicModel, runs_left: int,
                    powerups_owned: dict | None = None, now: float | None = None,
                    max_here: float | None = None, max_station: float | None = None,
                    avoid_travel: bool = False, only: set | None = None, by: str = "relics") -> list[PlanStep]:
    """Today's runs in order, each at the start level it will have, with the most ``by`` in total.

    Each run changes your recent clears and so the next run's start level (often one lower, which
    clears one more level). So the best entrance first is not always best overall: this tries every
    order of the best few entrances at each start level and keeps the order with the highest total.
    ``only`` limits it to picked entrances."""
    recent0 = list(stats.get("recent_clears") or [])
    highest0 = stats.get("highest_cleared") or 0
    at_start: dict[int, list[Pick]] = {}

    def pool(start: int) -> list[Pick]:
        if start not in at_start:
            picks = evaluate(stats, dungeons, model, start, None, now, max_here, max_station, by=by)
            if only is not None:
                at_start[start] = [p for p in picks if p.usable and p.dungeon.get("_id") in only]
            else:
                at_start[start] = [p for p in picks if p.usable and not p.too_far
                                   and (p.access != "travel" or not avoid_travel)]
        return at_start[start]

    def best_from(recent: list[int], highest: int, used: frozenset, left: int) -> tuple[float, list[PlanStep]]:
        if left <= 0:
            return 0.0, []
        start = F.starting_level(recent, highest)
        cands = [p for p in pool(start) if id(p.dungeon) not in used][:PLAN_CANDIDATES]
        best: tuple[float, list[PlanStep]] = (0.0, [])
        for p in cands:
            r, h = recent, highest
            if p.run.highest_cleared:
                r, h = next_clears(recent, p.run.highest_cleared), max(highest, p.run.highest_cleared)
            rest_v, rest = best_from(r, h, used | {id(p.dungeon)}, left - 1)
            total = p.value + rest_v
            # Ties keep the earlier (higher ranked) entrance first.
            if total > best[0] + 1e-9 or not best[1]:
                best = (total, [PlanStep(p, start, F.starting_level(r, h))] + rest)
        return best

    return best_from(recent0, highest0, frozenset(), max(0, runs_left))[1]
