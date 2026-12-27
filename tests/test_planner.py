from __future__ import annotations

from relic_planner import formulas as F
from relic_planner.planner import evaluate, todays_plan
from relic_planner.relic_model import RelicModel, fit
from relic_planner.sim import simulate_run

STATS = {"damage": 5000, "hp": 4000, "gather": 2_000_000, "craft": 4000, "explore": 6000,
         "radiationProt": {}, "weakness": {"thermal": 50}}


def dungeon(rooms, rm=0, dm=0, weak="kinetic", **kw):
    steps = [{"step": i, "type": t} for i, t in enumerate(rooms)]
    steps += [{"step": len(rooms), "type": "prefight"}, {"step": len(rooms) + 1, "type": "boss"}]
    return {"_id": kw.pop("id", "d"), "steps": steps, "reward_modifier": rm, "difficulty_modifier": dm,
            "boss_weakness": weak, "system": {"name": kw.pop("name", "Sys")}, **kw}


def test_streak_from_level_one_jumps():
    run = simulate_run(STATS, dungeon(["battle"]), 1)
    assert run.levels_cleared[0] == 1
    assert run.levels_cleared[1] - run.levels_cleared[0] in (1, 2, 5, 10)
    assert run.failed_level is not None


def test_streak_above_one_steps_by_one():
    run = simulate_run(STATS, dungeon(["battle"]), 5)
    assert run.levels_cleared == list(range(5, 5 + len(run.levels_cleared)))


def test_weakness_and_reward_change_the_ranking():
    ds = [dungeon(["battle"] * 3, rm=0, weak="kinetic", id="a", name="A"),
          dungeon(["battle"] * 3, rm=0, weak="thermal", id="b", name="B"),
          dungeon(["battle"] * 3, rm=40, weak="thermal", id="c", name="C"),
          dungeon(["battle"] * 3, rm=40, weak="thermal", id="d", name="D", already_ran=True)]
    picks = evaluate(STATS, ds, RelicModel(), 10)
    assert [p.dungeon["_id"] for p in picks] == ["c", "b", "a", "d"]
    plan = todays_plan(picks, 2)
    assert [p.dungeon["_id"] for p in plan] == ["c", "b"]


def test_relics_are_without_powerups_and_best_powerup_is_extra():
    d = dungeon(["battle"] * 4)
    p = evaluate(STATS, [d], RelicModel(), 10, {"dungeonStrength": 0})[0]
    base = simulate_run(STATS, d, 10)
    assert p.run.levels_cleared == base.levels_cleared          # the plan never assumes a Power-Up
    assert p.relics == RelicModel().predict(base, 0)
    if p.powerup:
        assert p.powerup in ("lifeRestore", "dungeonStrength") and p.gain_from_powerup > 0
        with_pu = simulate_run(STATS, d, 10, p.powerup)
        assert abs(RelicModel().predict(with_pu, 0) - p.relics - p.gain_from_powerup) < 1e-6
    else:
        assert p.gain_from_powerup == 0


def test_relic_formula_matches_logged_levels():
    from relic_planner.relic_model import relics_for_level
    # (level, reward %, relics) taken from real replays
    for lv, rm, want in [(62, 40, 190), (72, 40, 221), (61, 36, 182), (61, 34, 179), (60, 30, 171), (72, 30, 205)]:
        assert relics_for_level(lv, rm) == want


def test_check_logs_counts_cleared_and_failed_levels():
    from relic_planner.relic_model import check_logs
    lvl = lambda L, st, r: {"level": L, "steps": [{"type": "boss", "status": st}], "rewards": {"dungeon_relics": r}}
    m = check_logs([{"reward_modifier": 40, "steps": [lvl(62, "cleared", 190), lvl(63, "failed", 0)]}])
    assert (m.checked, m.matched) == (2, 2)
    m = check_logs([{"reward_modifier": 40, "steps": [lvl(62, "cleared", 999)]}])
    assert m.matched == 0 and "Warning" in m.describe()


def test_server_mode_matches_a_real_streak():
    # Stats, rooms and outcome of a real logged run (start 62, last clear 72, fails on 73).
    stats = {"damage": 28620, "hp": 191912, "gather": 710321, "craft": 41383, "explore": 65249,
             "weakness": {k: 60 for k in ["energy", "electromagnetic", "explosive", "incendiary", "kinetic", "chemical"]},
             "radiationProt": {"battling": 0, "gathering": 0, "crafting": 0, "exploring": 0}}
    d = dungeon(["explore", "craft", "explore", "craft"], dm=-11, weak="electromagnetic")
    run = simulate_run(stats, d, 62)
    assert run.levels_cleared == list(range(62, 73)) and run.failed_level == 73
    from relic_planner.sim import simulate_level
    end_hp = [simulate_level(stats, d, None, L)["steps"][-1]["hp_remaining"] for L in (62, 63, 72)]
    assert end_hp == [158447, 129911, 15557]
    assert RelicModel().predict(run, 40) == 2265


def test_entry_cost_and_start_level():
    assert F.entry_cost(10) == 1_000_000
    assert F.starting_level([30, 40, 51], 60) == 30
    assert F.starting_level([], 5) == 1


def test_upgrade_costs_match_game_formulas():
    from relic_planner.upgrades import Upgrade, cost, level_cost, radiation_cost
    assert level_cost(5, 10) == 185          # tetrahedral numbers: 220 - 35
    assert radiation_cost(50_000, 0, 10) == 1_625_000
    setup = {"battling": {"battle_boost": 5, "battle_tier": 45, "radiation_prot": 0, "obsidian_power": 537}}
    assert cost(setup, Upgrade("battling", "boost", 5)) == {"quantum_cores": 185}
    assert cost(setup, Upgrade("battling", "tier", 5)) == {"obsidian_power": level_cost(45, 50)}


def test_upgrades_scale_stats_and_protection():
    from relic_planner.upgrades import Upgrade, apply
    stats = {"damage": 28620, "hp": 191912, "radiationProt": {"battling": 0}}
    setup = {"battling": {"battle_boost": 5, "battle_tier": 45, "radiation_prot": 0}}
    st, su = apply(stats, setup, Upgrade("battling", "boost", 5))
    # base 18798.4384 x 1.10 x 1.45 = 29983.5
    assert st["damage"] == 29983 and su["battling"]["battle_boost"] == 10
    st, _ = apply(stats, setup, Upgrade("battling", "radiation", 8))
    assert st["radiationProt"]["battling"] == 80


def test_more_protection_never_hurts_a_deep_run():
    from relic_planner.upgrades import Upgrade, apply, relics_per_run
    stats = {"damage": 28620, "hp": 191912, "gather": 710321, "craft": 41383, "explore": 65249,
             "weakness": {"electromagnetic": 60}, "radiationProt": {"battling": 0}}
    setup = {"battling": {"battle_boost": 5, "battle_tier": 45, "radiation_prot": 0}}
    d = dungeon(["explore", "craft", "explore", "craft"], rm=40, dm=-11, weak="electromagnetic")
    before = relics_per_run(stats, [d], 62, RelicModel())
    st, _ = apply(stats, setup, Upgrade("battling", "radiation", 10))
    assert relics_per_run(st, [d], 62, RelicModel()) > before


def test_dashboard_view_builds_from_a_snapshot():
    import json
    from pathlib import Path
    from relic_planner.view import build
    snap = json.loads((Path(__file__).resolve().parent / "example_snapshot.json").read_text())
    v = build(snap)
    assert v["ok"] and v["entrances"] and v["upgrades"]["ok"]
    assert sum(r["in_plan"] for r in v["entrances"]) == 2
    json.dumps(v)   # the page receives it as JSON
    assert not build({"stats": None})["ok"]


def test_travel_limits_drop_far_entrances_from_the_plan():
    near = dungeon(["battle"], rm=0, id="near", dist_here=500, dist_station=9000)
    far = dungeon(["battle"], rm=40, id="far", dist_here=30000, dist_station=20000)
    here = dungeon(["battle"], rm=10, id="here", in_current_system=True, dist_here=0, dist_station=50000)
    picks = evaluate(STATS, [near, far, here], RelicModel(), 10, max_here=5000, max_station=5000)
    by = {p.dungeon["_id"]: p for p in picks}
    assert by["far"].too_far and not by["near"].too_far and not by["here"].too_far
    assert [p.dungeon["_id"] for p in todays_plan(picks, 3)] == ["here", "near"]
    # either route is enough: close to a station but far from you
    p = evaluate(STATS, [dungeon(["battle"], dist_here=30000, dist_station=1000)], RelicModel(), 10,
                 max_here=5000, max_station=5000)[0]
    assert not p.too_far
    # no limits set: nothing is too far
    assert not evaluate(STATS, [far], RelicModel(), 10)[0].too_far


def test_sequential_plan_raises_start_level_between_runs():
    from relic_planner.planner import sequential_plan
    stats = dict(STATS, recent_clears=[30, 30, 30], highest_cleared=30)
    ds = [dungeon(["battle"], rm=20, id="a"), dungeon(["battle"], rm=10, id="b"), dungeon(["battle"], rm=0, id="c")]
    seq = sequential_plan(stats, ds, RelicModel(), 3)
    assert [s.pick.dungeon["_id"] for s in seq] == ["a", "b", "c"]
    assert seq[0].start_level == 20
    for a, b in zip(seq, seq[1:]):
        assert b.start_level == a.next_start
    assert all(s.pick.relics > 0 for s in seq)


def test_powers_per_room_and_failed_level():
    from relic_planner.powers import for_run, per_room
    from relic_planner.sim import RunResult
    assert per_room(10) == 2 and per_room(5) == 1
    run = RunResult(start_level=10, levels_cleared=[10], failed_level=11, failed_cleared_types=["gather"])
    d = {"steps": [{"type": "battle"}, {"type": "gather"}, {"type": "craft"}, {"type": "boss"}]}
    assert for_run(run, d) == {"obsidian": 4, "ivory": 2 + 2, "iron": 2, "onyx": 0}


def test_shared_feed_freshness(tmp_path):
    import json
    from relic_planner.shared import SharedFeed
    (tmp_path / "shared_dungeons.json").write_text(json.dumps({"format": 1, "generated_at": 1000, "dungeons": []}))
    f = SharedFeed("dungeons.json", "dungeons", tmp_path, enabled=False)
    assert f.fresh(4500, now=5000) is not None and f.fresh(3600, now=5000) is None
    assert f.newer_than(900, 4500, now=5000) and not f.newer_than(1000, 4500, now=5000)
    (tmp_path / "shared_bad.json").write_text(json.dumps({"format": 2, "generated_at": 1, "dungeons": []}))
    assert SharedFeed("bad.json", "dungeons", tmp_path, enabled=False).doc is None


def test_read_without_stats_keeps_the_last_ones():
    from relic_planner.dashboard import keep_stats
    old = {"now": 100, "stats": {"a": 1}}
    keep_stats(old, None)
    new = {"now": 200, "stats": None}
    keep_stats(new, old)
    assert new["stats"] == {"a": 1} and new["stats_at"] == 100
    fresh = {"now": 300, "stats": {"a": 2}}
    keep_stats(fresh, new)
    assert fresh["stats_at"] == 300


def test_next_clears_keeps_the_last_six():
    from relic_planner.planner import next_clears
    assert next_clears([73, 73, 75, 73, 74, 73], 74) == [73, 75, 73, 74, 73, 74]
    assert next_clears([70, 71], 72) == [70, 71, 72]
    assert next_clears(None, 5) == [5]


def test_reward_boost_multiplies_and_each_log_is_checked_at_its_own_boost():
    from relic_planner.relic_model import check_logs, relics_for_level, row_boost
    # 2026-12-06 log: Reward Bonus +30%, Dungeon Reward Boost 45% (it is 46% now)
    assert [relics_for_level(L, 30, 45) for L in (65, 66, 67, 68)] == [269, 273, 277, 281]
    lvl = lambda n, got: {"level": n, "steps": [{"type": "boss", "status": "cleared"}],
                          "rewards": {"dungeon_relics": got}}
    old = {"reward_modifier": 40, "steps": [lvl(62, relics_for_level(62, 40))]}
    mid = {"reward_modifier": 30, "steps": [lvl(L, g) for L, g in ((65, 269), (66, 273), (67, 277), (68, 281))]}
    new = {"reward_modifier": 40, "steps": [lvl(63, relics_for_level(63, 40, 46))]}
    assert row_boost(old, 46) == 0 and row_boost(mid, 46) == 45 and row_boost(new, 46) == 46
    m = check_logs([old, mid, new], 46)
    assert (m.checked, m.matched, m.boost_checked) == (6, 6, 1)
    assert "not seen" not in m.describe()
    assert "not seen in a log yet" in check_logs([old], 46).describe()


def test_reward_boost_multiplies_dungeon_powers():
    from relic_planner import powers as PW
    assert [PW.per_room(L, 45) for L in (65, 66)] == [20, 21]       # 2026-12-06 log, explore rooms
    assert PW.per_room(65) == 14
    rows = [{"reward_modifier": 30, "steps": [
        {"level": 65, "steps": [{"type": "explore", "status": "cleared"}, {"type": "gather", "status": "cleared"},
                                {"type": "boss", "status": "cleared"}],
         "rewards": {"dungeon_relics": 269, "obsidian_power": 20, "ivory_power": 20, "iron_power": 0, "onyx_power": 20}}]}]
    assert PW.check_logs(rows, 46) == (1, 1)


def test_pvp_buffs_from_api_add_the_dungeon_tile():
    from relic_planner import pvp_buffs as P
    user = {"battlefield": [{"rewards": {"bonus": "gathering", "amount": 10}},
                            {"rewards": {"bonus": "battling", "amount": 15}},
                            {"rewards": {"bonus": "dungeon", "amount": 5}}]}
    s = P.from_user(user, 100)
    assert s["stats"] == {"battling": 20, "gathering": 15, "crafting": 5, "exploring": 5}
    assert s["tiles"] == 3 and s["squad"] and not s["solo"] and s["source"] == "game API"
    assert P.from_user({}) is None and P.from_user({"battlefield": []})["tiles"] == 0


def test_read_api_adds_pvp_buffs_without_changing_the_plan():
    from relic_planner.reader import read_api
    class _API:
        def get(self, ep):
            return (1000, {"dungeons": []}) if ep == "/public/solodungeons" else (None, None)

        def user(self):
            return 1000, {"battlefield": [{"rewards": {"bonus": "battling", "amount": 15}}]}
    data = read_api(_API())
    assert data["pvp"]["stats"]["battling"] == 15


def test_ranking_and_plan_can_put_a_dungeon_power_first():
    from relic_planner import powers as PW
    from relic_planner.planner import sequential_plan
    from relic_planner.view import build
    gather = dungeon(["gather"] * 3, weak="thermal", id="g")
    explore = dungeon(["explore"] * 3, weak="thermal", id="e")
    ds = [gather, explore]
    for kind, first, d in (("ivory", "g", gather), ("onyx", "e", explore)):
        picks = evaluate(STATS, ds, RelicModel(), 10, by=kind)
        assert picks[0].dungeon["_id"] == first
        assert picks[0].value == PW.for_run(picks[0].run, d)[kind] > 0 and picks[1].value == 0
        assert picks[0].relics == RelicModel().predict(picks[0].run, 0)   # relics stay relics
        stats = dict(STATS, recent_clears=[10, 10, 10], highest_cleared=10)
        assert sequential_plan(stats, ds, RelicModel(), 1, by=kind)[0].pick.dungeon["_id"] == first
    # all four together, and an unknown choice falls back to relics
    top = evaluate(STATS, ds, RelicModel(), 10, by="powers")[0]
    assert top.by == "powers" and top.value == sum(PW.for_run(top.run, top.dungeon).values())
    assert [p.dungeon["_id"] for p in evaluate(STATS, ds, RelicModel(), 10, by="nope")] == \
           [p.dungeon["_id"] for p in evaluate(STATS, ds, RelicModel(), 10)]
    import json
    from pathlib import Path
    snap = json.loads((Path(__file__).resolve().parent / "example_snapshot.json").read_text())
    v = build(snap, by="ivory")
    assert v["by"] == "ivory" and v["plan_value"] == sum(p["powers"]["ivory"] for p in v["plan"])
    usable = [r for r in v["entrances"] if r["usable"] and not r["too_far"]]
    assert [r["value"] for r in usable] == sorted((r["value"] for r in usable), reverse=True)
    assert build(snap)["by"] == "relics"


def _example_run():
    """An example run: start 40, cleared through 55, failed the boss on 56, Reward +30%,
    Dungeon Reward Boost +60%. Rooms each level: craft, explore, gather, gather, prefight, boss."""
    import math
    rooms = ["craft", "explore", "gather", "gather", "prefight", "boss"]
    steps = []
    for L in range(40, 57):
        ok = L < 56
        st = [{"type": t, "status": "cleared" if (ok or t != "boss") else "failed"} for t in rooms]
        p = math.floor(0.22 * L * 1.6)
        steps.append({"level": L, "steps": st, "rewards": {
            "dungeon_relics": math.floor(2.2 * L * 1.3 * 1.6) if ok else 0,
            "obsidian_power": p if ok else 0, "ivory_power": 2 * p, "iron_power": p, "onyx_power": p}})
    return {"reward_modifier": 30, "steps": steps}


def test_boost_is_taken_from_the_newest_log_when_the_read_misses_it():
    from relic_planner.relic_model import check_logs, log_boost
    from relic_planner import powers as PW
    row = _example_run()
    assert log_boost(row) == 60
    assert sum(x["rewards"]["dungeon_relics"] for x in row["steps"]) == 3470
    assert sum(x["rewards"]["obsidian_power"] for x in row["steps"]) == 260
    for read in (None, 0, 45):
        m = check_logs([row], read)
        assert m.reward_boost == 60 and m.matched == m.checked == 17
        assert "+60%" in m.describe()
    assert check_logs([row], 60).boost_note() is None
    assert check_logs([], None).reward_boost == 0
    assert PW.check_logs([row], 84) == (17, 17)


def test_reward_boost_is_read_in_any_shape_and_kept_with_old_stats():
    from relic_planner.solo_stats import skill_value
    from relic_planner.reader import solo_from_user
    from relic_planner.dashboard import keep_stats
    assert skill_value(84) == 84 and skill_value("84") == 84.0
    assert skill_value({"level": 84}) == 84 and skill_value({"value": 6}) == 6
    assert skill_value(True) is None and skill_value(None) is None and skill_value("x") is None
    # No usable stats in this answer, but the skill is there: the boost still comes through.
    got = solo_from_user({"skills": {"dungeon_reward_boost": {"level": 84}}})
    assert got["reward_boost"] == 84
    old = {"stats": {"damage": 1}, "now": 1}
    keep_stats(got, old)
    assert got["stats"]["reward_boost"] == 84 and "reward_boost" not in old["stats"]


def test_plan_cards_match_the_table_and_are_most_relics_first():
    import json
    from pathlib import Path
    from relic_planner.view import build
    data = json.loads((Path(__file__).parent / "example_snapshot.json").read_text())
    v = build(data, with_upgrades=False)
    by_name = {r["system"]: r["relics"] for r in v["entrances"]}
    rel = [c["relics"] for c in v["plan"]]
    assert rel == sorted(rel, reverse=True)
    assert all(by_name[c["system"]] == c["relics"] and c["start_level"] == v["start_level"] for c in v["plan"])


# Close to a logged run: start 86, Dungeon Strength used, cleared 96 and paid 6,336 relics.
REAL = {"damage": 128700, "hp": 833400, "gather": 3_400_000, "craft": 320_000, "explore": 332_000, "reward_boost": 100,
        "highest_cleared": 97, "weakness": {"electromagnetic": 60},
        "radiationProt": {"battling": 60, "gathering": 30, "crafting": 50, "exploring": 60}}
REAL_ENTRANCE = dungeon(["gather", "gather", "explore", "explore"], rm=44, dm=-13, weak="electromagnetic", name="Real")


def _real(stats=None, **kw):
    from relic_planner.view import build
    return build({"stats": {**REAL, **(stats or {})}, "dungeons": [REAL_ENTRANCE], "now": 1000}, **kw)


def test_typed_start_level_and_powerup_give_what_the_run_paid():
    v = _real(start_level=86, using="dungeonStrength")
    r = v["plan"][0]
    assert (v["start_level"], v["start_source"], r["highest"], r["relics"]) == (86, "typed", 96, 6336)
    assert (r["using"], r["using_gain"]) == ("Dungeon Strength", 608)
    assert _real(start_level=86)["plan"][0]["relics"] == 5728


def test_unknown_clears_give_a_labelled_estimate_from_the_highest_level():
    v = _real()
    assert (v["start_level"], v["start_source"]) == (87, "estimate")
    v = _real({"recent_clears": [94, 94, 96, 96, 96, 97]})
    assert (v["start_level"], v["start_source"]) == (86, "clears")


def test_block_chance_outcomes_add_up_and_match_random_runs():
    import math
    import random

    from relic_planner import sim
    runs = sim.block_chance_runs(REAL, REAL_ENTRANCE, 86)
    assert abs(sum(p for _, p in runs) - 1) < 1e-4
    level, n, wins, rng = 97, 20_000, 0, random.Random(1)
    chance, rounds = sim.boss_win_chance(REAL, REAL_ENTRANCE, level)
    before = sim.simulate_level(REAL, REAL_ENTRANCE, None, level)["steps"][-2]["hp_remaining"]
    hit = math.floor(F.boss_dmg(level) * 1.25 * 0.87)
    rad = F.radiation_damage(REAL["hp"], "boss", REAL["radiationProt"], F.protection_needed(level))
    for _ in range(n):
        hp = before
        for r in range(1, rounds + 1):
            hp -= 0 if rng.random() < sim.BLOCK_CHANCE else hit
            if hp > 0 and r < rounds and sim._rad_round(r):
                hp -= rad
            if hp <= 0:
                break
        wins += hp > 0
    assert 0 < chance < 1 and abs(wins / n - chance) < 0.015


def test_block_chance_shows_a_likely_range():
    r = _real(start_level=86, using="blockChance")["plan"][0]
    low, high = r["likely"]["relics"]
    assert low < high and low <= r["relics"] <= high and r["likely"]["top"][0] < r["likely"]["top"][1]
    assert _real(using="dungeonStrength")["plan"][0]["likely"] is None
    assert _real(using="nonsense")["using"] is None
