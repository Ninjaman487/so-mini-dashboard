import json
import math

from craftlevels import craft_levels as L


def base(**kw):
    p = {"level": 100, "xp": 0, "target": 1000, "scrap": 0}
    p.update(kw)
    return p


def test_terms():
    assert L.module_boost(902, 16, 100) == 2092
    assert math.isclose(L.empire_pct(60_000), 50)
    assert L.craftron_bonus({"level": 100}) == 100
    assert L.craftron_bonus({"level": 100, "tiles": 25}) == 125            # PvP adds to the first sum
    assert L.craftron_bonus({"level": 100, "forge": 10}) == 130
    assert L.craftron_bonus({"level": 100, "craftron_level": 2000}) == 200  # module x(1 + boost/2000)
    assert L.craftron_bonus({"level": 100, "body": True, "premium": True}) == 121
    assert L.craftron_bonus({"level": 182}) == round(182 * 1.09 ** 2, 2)   # XP Mastery above 180
    assert L.convert(1000, 150.5) == 2505


def test_levels_one_conversion():
    # bonus 100% -> 2 XP per scrap; 1000 + 1100 = 2100 XP for two levels
    r = L.plan(base(scrap=1050), stepwise=False)
    assert r["gained"] == 2 and r["scrap_left"] == 0
    assert L.plan(base(scrap=1049), stepwise=False)["gained"] == 1


def test_stepwise_beats_all_at_once():
    p = base(level=200, target=1e6, scrap=5e6)
    a, s = L.plan(p, stepwise=False), L.plan(p, stepwise=True)
    assert s["level"] + s["progress"] > a["level"] + a["progress"]


def test_blueprints():
    p = {"level": 100, "tech": 50, "bp_scrap": 400, "cat": 10}
    # t = 75 + 400 = 475; +30% Cat -> 617.5
    assert math.isclose(L.blueprint_xp(p), 617.5)
    p.update(premium=True, tiles=10, forge=100, starter=True, catalyst=10)
    assert math.isclose(L.blueprint_xp(p), 617.5 * 1.2 * 2.5 * 2 * 1.1)
    r = L.plan(base(scrap=950, blueprints=2, bp_scrap=400), stepwise=True)
    assert r["blueprints_used"] == 2 and r["scrap_left"] == 0


def test_no_target():
    assert L.plan(base(target=0, scrap=10))["gained"] == 0


def test_prefill():
    user = {"levels": {"crafting_level": 140, "crafting_current_xp": 500, "crafting_target_xp": 9000},
            "skills": {"base_module_efficiency_boost": 100, "crafting_base_xp_boost": 40},
            "materials": [{"name": "Metal scrap", "quantity": 123456}],
            "pet_slots": [{"pet": {"name": "Cat", "level": 18}}], "empire": {"empirePower": 60000, "xpBonus": 50}, "globalBoosts": [{"name": "XP", "value": 25}],
            "premium": True, "companionBonuses": {"crafting_xp": 5.561, "gathering_yield": 9},
            "battlefield": [{"rewards": {"bonus": "crafting", "amount": 15}}, {"rewards": {"bonus": "crafting", "amount": 5}},
                            {"rewards": {"bonus": "gathering", "amount": 25}}],
            "base": {"bodyType": "rocky", "bodyBonus": "crafting",
                     "modules": [{"name": "Craftron 3000", "level": 300, "tier": 10, "unlocked": True}]},
            "ship": {"weapon": {"catalysts": [{"stat": "crafting_xp", "rarity": "legendary", "range": 100},
                                              {"stat": "crafting_xp", "rarity": "legendary", "range": 100, "activity": "battling"}]}},
            "squadron": {"buildings": [{"name": "Forge", "level": 7}],
                         "dungeons": {"statistics": {"craftingRuns": {"highest": 6}}}}}
    p = L.prefill(user)
    assert p["level"] == 140 and p["xp"] == 500 and p["target"] == 9000 and p["scrap"] == 123456
    assert p["craftron_level"] == 300 and p["craftron_tier"] == 10 and p["efficiency"] == 100
    assert p["tech"] == 40 and p["cat"] == 18 and p["premium"] and p["body"] and p["empire"] == 50 and p["global"] == 25
    assert p["xeno"] == 5.56 and p["tiles"] == 20 and p["tiles_count"] == 2 and p["tile_list"] == [15, 5]
    assert p["catalyst"] == 40 and p["forge"] == 7 and p["dungeon"] == 6
    assert L.prefill(None) == {}


def test_addon_route():
    class Api:
        def user(self):
            return 1000, {"levels": {"crafting_level": 5}}

    class Reader:
        api = Api()

    a = L.CraftLevelsAddon()
    a.reader = Reader()
    body, ctype, code = a.handle_get("/api/craft-levels", {})
    assert code == 200 and json.loads(body)["current"]["level"] == 5
    assert a.handle_get("/api/other", {}) is None
    assert "Crafting Levels" in a.page()
