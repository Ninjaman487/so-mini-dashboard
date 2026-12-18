"""Stats and Upgrades tab: Squad Dungeon stats and upgrade costs."""
import math

from squadstats import squadstats as Q


def user(**over):
    u = {
        "stats": {"power": 60, "precision": 500, "evasion": 400, "hull": 150, "available": 2},
        "skills": {"battling_weapon_boost": 20, "battling_precision_boost": 10, "battling_evasion_boost": 20,
                   "battling_hull_boost": 10, "gathering_rare_base_drop": 100, "gathering_common_base_drop": 92,
                   "voyager_reward_boost": 100, "base_module_efficiency_boost": 100, "dungeon_battle_boost": 30,
                   "dungeon_gather_boost": 5, "dungeon_craft_boost": 5, "dungeon_explore_boost": 5,
                   "dungeon_reward_boost": 100},
        "dungeons": {"battling": {"battle_boost": 5, "battle_tier": 40}, "gathering": {"gather_boost": 5, "gather_tier": 45},
                     "crafting": {"craft_boost": 5, "craft_tier": 50}, "exploring": {"explore_boost": 5, "explore_tier": 48}},
        "ship": {s: {"value": v} for s, v in zip(Q.SLOTS, (10000, 12000, 8000, 8500, 11000, 10500))},
        "clones": [{}] * 6, "droids": [{}] * 7,
        "pet_slots": [{"pet": {"name": n, "level": 20}} for n in ("Dog", "Dragon", "Owl", "Cat")],
        "levels": {"crafting_level": 120},
        "base": {"stellarium": 3, "modules": [{"name": "Craftron 3000", "level": 1200, "tier": 10, "active": True,
                                                "unlocked": True, "upgradeWith": ["luminaris"]}]},
        "materials": [{"name": "luminaris", "quantity": 3000}],
        "currency": {"quantum_cores": 50},
        "battlefield": [{"rewards": {"bonus": "exploring", "amount": 20}}],
        "squadron": {"buildings": [{"name": "Forge", "level": 60}], "currency": {"water": 5e9, "silicon": 1e7}},
    }
    u.update(over)
    return u


def test_squad_stats_follow_the_formulas():
    u = user()
    s = Q.stats(u)
    S = (60 + 500 + 400 + 150 + 2) // 4
    setup = lambda b, t, tech: (1 + b / 100) * (1 + t / 100) * (1 + tech / 100)
    dmg = (S + 10000) * 1.30 * 1.2 * setup(5, 40, 30)
    assert s["solo"]["damage"] == math.floor(dmg)
    assert s["squad"]["damage"] == math.floor(dmg)                     # no Battling or Dungeon tiles
    explore = (11000 + 10500) * 3 * 1.2 * setup(5, 48, 5)
    assert s["squad"]["explore"] == math.floor(explore * 1.20)          # Exploring tiles +20%
    craftron = 1200 * 1.10 * 2
    craft = 120 * (1 + sum((10000, 12000, 8000, 8500, 11000, 10500)) / 1000) * (1 + craftron / 1000) * 1.2 * setup(5, 50, 5)
    assert s["solo"]["craft"] == math.floor(craft)
    assert s["squad"]["craft"] == math.floor(craft * (1 + 3 * 60 / 100))
    hp = (S + 12000) * 1.30 * 6 * 1.2 * setup(5, 40, 30)
    assert s["solo"]["hp"] == math.floor(hp)


def test_missing_inputs_leave_a_stat_blank():
    u = user()
    del u["clones"]
    assert Q.stats(u)["solo"]["hp"] is None
    u = user(battlefield=None)
    assert Q.stats(u)["squad"]["damage"] is None and Q.stats(u)["solo"]["damage"] is not None


def test_costs():
    assert Q.skill_cost(34, 35) == 2 * 35
    assert Q.skill_cost(0, 100) == 100 * 101
    assert Q.module_level_cost(0, 600) == 600 * 601 // 2
    assert Q.module_level_cost(1200, 1210) == (1210 * 1211 - 1200 * 1201) // 2 * 4
    assert Q.tier_cost(10, 11) == 11
    assert Q.tier_cost(99, 101) == 100 * 2 + 101 * 2
    assert Q.tier_cost(149, 150) == 150 * 4
    c = Q.forge_cost(90)
    assert c["water"] == math.floor(1e6 * 91 * 91 ** 0.6) and c["silicon"] == math.floor(1e4 * 91 * 91 ** 0.6)
    assert Q.forge_cost(260)["water"] == math.floor(2e6 * 261 * 261 ** 0.7)


def test_planner_without_a_dungeons_read_still_ranks_craft():
    p = Q.plan(user(), None)
    assert p["ok"] and not p["relics_known"]
    rows = {r["key"]: r for r in p["options"]}
    assert rows["tech:dungeon_craft_boost"]["craft"] > 0
    assert rows["tech:dungeon_reward_boost"]["maxed"]
    assert rows["forge"]["craft"] > 0 and rows["forge"]["afford"] in (None, False)
    assert rows["tech:dungeon_battle_boost"]["afford"] is False      # 330 Quantum Cores, 50 held
    assert rows["gear:weapon"]["change"]["damage"] > 0


def test_view_has_every_stat():
    v = Q.view(user(), None)
    assert [r["stat"] for r in v["stats"]] == list(Q.STAT_NAMES)
    assert v["tiles"]["exploring"] == 20 and v["forge"] == 60
