from relic_planner.dashboard import keep_stats
from relic_planner.reader import solo_from_user
from relic_planner.solo_stats import dungeon_level_bonus, solo_stats_from_user
from relic_planner.view import stats_note


def _part(value, **kw):
    return dict({"value": value, "catalysts": []}, **kw)


USER = {
    "stats": {"power": 10, "precision": 20, "evasion": 30, "hull": 39, "available": 1},   # 100 // 4 = 25
    "skills": {"battling_weapon_boost": 10, "battling_precision_boost": 10, "battling_evasion_boost": 5,
               "battling_hull_boost": 5, "gathering_rare_base_drop": 50, "gathering_common_base_drop": 50,
               "voyager_reward_boost": 50, "base_module_efficiency_boost": 100,
               "dungeon_battle_boost": 0, "dungeon_gather_boost": 0, "dungeon_craft_boost": 0, "dungeon_explore_boost": 0},
    "ship": {"weapon": _part(975, bonuses=["kinetic"]), "shield": _part(475, bonuses=["energy", "chemical"]),
             "laser": _part(300, catalysts=[{"stat": "gathering_yield", "rarity": "rare", "range": 50, "halved": False},
                                            {"stat": "gathering_yield", "rarity": "rare", "range": 50, "halved": True}]),
             "probes": _part(200), "engine": _part(100), "sensors": _part(150)},
    "clones": [{}, {}], "droids": [{}, {}, {}],
    "pet_slots": [{"pet": {"name": "Dragon", "level": 10}}, {"pet": {"name": "Dog", "level": 20}}],
    "levels": {"crafting_level": 100},
    "base": {"bodyType": "rocky", "modules": [{"name": "Craftron 3000", "level": 100, "tier": 4, "unlocked": True, "active": True}]},
    "dungeons": {"battling": {"battle_boost": 10, "battle_tier": 0, "radiation_prot": 2},
                 "gathering": {"gather_boost": 0, "gather_tier": 50, "radiation_prot": 0},
                 "exploring": {"explore_boost": 0, "explore_tier": 0, "radiation_prot": 1},
                 "crafting": {"craft_boost": 0, "craft_tier": 10, "radiation_prot": 0}},
    "statistics": {"dungeonHighestLevel": 12},
    "reputation": 10, "premium": True, "companionBonuses": {"gathering_yield": 5},
    "battlefield": [{"rewards": {"bonus": "gathering", "amount": 15}}, {"rewards": {"bonus": "battling", "amount": 10}}],
    "squadron": {"buildings": [{"name": "Amplifier", "level": 5}]},
}


def test_solo_stats_follow_the_game_formulas():
    s = solo_stats_from_user(USER)
    assert s["damage"] == int(1000 * 1.2 * 1.1 * 1.1)                      # Dragon 1.1, battle boost 1.1
    assert s["hp"] == int(500 * 1.1 * 2 * 1.1 * 1.1)
    assert s["explore"] == 250 * 2
    assert s["craft"] == int(100 * (1 + 2200 / 1e3) * (1 + 208 / 1e3) * 1.1)  # parts 2200; Craftron 100 * 1.04 * 2
    # A run's gather leaves out the Gathering page bonuses; the page figure adds them:
    # Amplifier 10 + reputation 10 + companions 5 + battlefield 15 + subscription 10 + catalyst 10 + 5
    assert s["gather"] == int(500 * 2 * 3 * 1.2 * 1.5)
    assert abs(s["page_gather"] - 500 * 2 * 3 * 1.2 * 1.5 * 1.65) < 1e-6
    assert s["radiationProt"] == {"battling": 20, "gathering": 0, "crafting": 0, "exploring": 10}
    assert s["weakness"] == {"energy": 15, "electromagnetic": 0, "explosive": 0, "incendiary": 0,
                             "kinetic": 30, "chemical": 15}
    assert s["highest_cleared"] == 12
    anomaly = dict(USER, ship=dict(USER["ship"], weapon=_part(975, anomaly=True)))
    assert set(solo_stats_from_user(anomaly)["weakness"].values()) == {45, 30}   # 30 everywhere, plus 15 for each shield bonus


def test_missing_inputs_give_none_not_a_guess():
    s = solo_stats_from_user({k: v for k, v in USER.items() if k != "droids"})
    assert s["gather"] is None and s["damage"] is not None
    assert solo_stats_from_user({"dungeons": {}}) is None
    assert dungeon_level_bonus(0) == 0 and dungeon_level_bonus(12) == 25 + 20 + 6


def test_api_stats_need_every_stat():
    full = dict(solo_from_user(USER), now=10, user_at=10)
    keep_stats(full, None)
    assert full["stats_computed"] and full["stats_at"] == 10 and "stats_api" not in full
    assert stats_note(full) == "Solo stats worked out from the game API"
    partial = dict(solo_from_user({k: v for k, v in USER.items() if k != "droids"}), now=20)
    keep_stats(partial, None)
    assert not partial.get("stats") and "stats_api" not in partial
    later = dict(solo_from_user({k: v for k, v in USER.items() if k != "droids"}), now=30)
    keep_stats(later, full)                       # a read without stats keeps the last ones
    assert later["stats"] == full["stats"] and later["stats_at"] == 10


def test_skills_sent_as_objects_give_the_same_stats():
    import copy
    obj = copy.deepcopy(USER)
    obj["skills"] = {k: {"level": v} for k, v in USER["skills"].items()}
    obj["skills"]["dungeon_battle_boost"] = {"level": 20}
    plain = copy.deepcopy(USER)
    plain["skills"]["dungeon_battle_boost"] = 20
    assert solo_stats_from_user(obj) == solo_stats_from_user(plain)
    assert solo_stats_from_user(plain)["damage"] > solo_stats_from_user(USER)["damage"]   # the tech counts
