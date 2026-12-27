from datetime import datetime, timezone

from relic_planner.tracker import Ledger, counters

MID = datetime(2026, 12, 17, tzinfo=timezone.utc).timestamp()


def _user(runs, relics):
    return {"statistics": {"soloDungeonRuns": runs, "relicsEarned": relics, "dungeonHighestLevel": 84}}


def _ent(i, ran):
    return {"_id": i, "already_ran": ran}


def test_counters_need_both_totals():
    assert counters(_user(57, 123456)) == {"runs": 57, "relics": 123456, "highest": 84}
    assert counters({"statistics": {"soloDungeonRuns": 5}}) is None
    assert counters(None) is None


def test_run_between_reads_gets_its_relics_and_prediction(tmp_path):
    L = Ledger(tmp_path / "l.json")
    L.note(MID - 7200, counters(_user(100, 50_000)), [_ent("old", True), _ent("a", False)], MID - 7200)
    L.predict([{"id": "a", "usable": True, "relics": 4300, "highest": 84, "system": "Vega", "reward_modifier": 30}])
    L.note(MID + 1800, counters(_user(100, 50_000)), [_ent("a", False)], MID + 1800)
    L.note(MID + 3600, counters(_user(101, 54_321)), [_ent("a", True)], MID + 3600)
    s = Ledger(tmp_path / "l.json").summary(now=MID + 4000)          # reloads from disk
    r = s["runs"][0]
    assert (r["relics"], r["runs"], r["predicted"], r["system"], r["reward_modifier"]) == (4321, 1, 4300, "Vega", 30)
    assert s["today"] == 4321 and s["matched"] == 1
    assert L.runs_today(MID + 4000) == 1


def test_ran_flag_a_read_late_still_matches():
    L = Ledger(None)
    L.note(MID + 100, counters(_user(10, 1000)), [_ent("a", False), _ent("b", False)], MID + 100)
    L.predict([{"id": i, "usable": True, "relics": 500} for i in ("a", "b")])
    L.note(MID + 1900, counters(_user(11, 1600)), [_ent("a", False), _ent("b", False)], MID + 1900)
    L.note(MID + 3700, counters(_user(11, 1600)), [_ent("a", False), _ent("b", True)], MID + 3700)
    r = L.summary(now=MID + 4000)["runs"][0]
    assert (r["relics"], r["predicted"]) == (600, 500)


def test_two_runs_between_reads_are_one_row():
    L = Ledger(None)
    L.note(MID + 100, counters(_user(10, 1000)), [], MID + 100)
    L.note(MID + 1900, counters(_user(12, 2000)), [], MID + 1900)
    r = L.summary(now=MID + 2000)["runs"][0]
    assert (r["runs"], r["relics"], r["predicted"]) == (2, 1000, None)


def test_runs_today_unknown_without_a_read_across_midnight():
    L = Ledger(None)
    L.note(MID - 600, counters(_user(10, 1000)), [], MID - 600)
    assert L.runs_today(MID + 60) is None                          # no read since midnight
    L.note(MID + 7200, counters(_user(11, 1500)), [], MID + 7200)
    assert L.runs_today(MID + 7300) is None                        # the run may be from before midnight
    L2 = Ledger(None)
    L2.note(MID - 600, counters(_user(10, 1000)), [], MID - 600)
    L2.note(MID + 600, counters(_user(10, 1000)), [], MID + 600)
    L2.note(MID + 7200, counters(_user(11, 1500)), [], MID + 7200)
    assert L2.runs_today(MID + 7300) == 1


def test_dashboard_view_has_a_tracker(tmp_path):
    from relic_planner.dashboard import DungeonsAddon
    from relic_planner.tracker import Ledger as Led
    a = DungeonsAddon()
    a.ledger = Led(tmp_path / "l.json")
    a.ledger.note(MID, counters(_user(10, 1000)), [], MID)
    assert a.ledger.summary(now=MID)["complete"] is False


def test_levels_from_relics_finds_the_real_run():
    from relic_planner.tracker import levels_from_relics
    # levels 30 to 41 at +25% Reward Bonus and +50% Dungeon Reward Boost pay 1,752
    assert (30, 41) in levels_from_relics(1752, 25, 50, 60)
    assert levels_from_relics(1753, 25, 50, 60) == []


def test_run_levels_come_from_what_each_run_paid():
    L = Ledger(None)
    L.note(MID, counters({**_user(10, 0), "skills": {"dungeon_reward_boost": 100}}), [], MID)
    relics, t = 0, MID
    for k, (start, top, rm) in enumerate([(71, 82, 50), (71, 84, 48), (72, 84, 48)]):
        pay = sum(int(2.2 * lv * (1 + rm / 100) * 2) for lv in range(start, top + 1))
        relics, t = relics + pay, t + 3600
        L.note(t, counters({**_user(11 + k, relics), "skills": {"dungeon_reward_boost": 100}}),
               [{"_id": f"e{k}", "already_ran": True, "reward_modifier": rm}], t)
    assert [r["top"] for r in L.summary(now=t)["runs"]] == [84, 84, 82]
    assert L.recent_clears() == []                 # three of the last six runs were never seen


def _read(runs, relics, high):
    return counters({"statistics": {"soloDungeonRuns": runs, "relicsEarned": relics, "dungeonHighestLevel": high},
                     "skills": {"dungeon_reward_boost": 100}})


def _tracked(tops):
    """A ledger that saw each run on its own, one an hour, from run 100 on."""
    from relic_planner.formulas import starting_level
    from relic_planner.relic_model import relics_for_level
    L, relics, t, seen, high = Ledger(None), 0, MID, [90] * 6, 90
    L.note(t, _read(100, 0, high), [], t)
    for k, top in enumerate(tops):
        start = starting_level(seen[-6:], high)
        relics += sum(relics_for_level(lv, 40, 100) for lv in range(start, top + 1))
        high, t = max(high, top), t + 3600
        seen.append(top)
        L.note(t, _read(101 + k, relics, high), [{"_id": f"e{k}", "already_ran": True, "reward_modifier": 40}], t)
    return L, t, relics


def test_start_level_needs_all_six_clears_and_drops_old_ones_after_a_gap():
    from relic_planner.formulas import starting_level
    tops = [91, 90, 90, 93, 92, 90]
    L, t, relics = _tracked(tops)
    assert L.recent_clears() == tops and starting_level(tops, 93) == 80
    # Two runs before the next read: their clears are unknown, so the six old ones no longer count.
    L.note(t + 3600, _read(108, relics + 13_000, 97), [], t + 3600)
    assert L.recent_clears() == []


def test_runs_after_a_time_are_counted():
    L, t, _ = _tracked([91, 90])
    assert L.runs_after(t + 60) == (0, 0)
    assert L.runs_after(t - 60) == (0, 1)          # between the two reads around the last run
    assert L.runs_after(MID) == (2, 0)
