from crafts import crafts as C


def test_pvp_sensors_match_real_items():
    # Enhanced PvP blueprints roll the max with the #1 crafting level; values seen in game.
    assert C.craft_range(102, pvp=True, top_craft_level=172)[3] == 6160
    assert C.craft_range(103, pvp=True, top_craft_level=174)[3] == 6262
    assert C.craft_range(113, pvp=True, top_craft_level=178)[3] == 6960


def test_min_and_max():
    lo_pct, hi_pct, lo, hi = C.craft_range(114, "legendary", craft_level=140, cat=18, dungeon=0, squad=0, slider=-30)
    assert hi_pct == 170 and lo_pct == -30 + 18 + 70
    assert hi == int(10 * 2.7 * 2 * 114) and lo == int(10 * 1.58 * 2 * 114)
    # the minimum is capped at the maximum
    assert C.craft_range(10, craft_level=200, cat=200, slider=0)[0] == 230


def test_dungeon_bonus_steps():
    assert [C.dungeon_bonus(x) for x in (0, 5, 10, 20, 25)] == [0, 25, 45, 75, 85]


def test_booster():
    b = C.module_boost(902, 16, 100)
    assert b == 2092
    assert C.with_anomaly(6000, 100, 140, b) == 6000 + 7584  # 2000 * (1.70 + 2.092) = 7584
    assert C.anomaly_cost(b) == 300_000_000 * (1 + 20.92)


def test_prefill():
    user = {"levels": {"exploring_level": 114, "crafting_level": 140},
            "skills": {"base_module_efficiency_boost": 100},
            "pet_slots": [{"pet": {"name": "Dog", "level": 3}}, {"pet": {"name": "Cat", "level": 18}}],
            "squadron": {"dungeons": {"statistics": {"craftingRuns": {"highest": 6}}}},
            "base": {"modules": [{"name": "Item booster", "level": 902, "tier": 16, "unlocked": True}]},
            "inventory": [{"name": "Legendary Sensors", "type": "sensors", "level": 113, "rarity": "legendary",
                           "value": 6960, "pvp": True, "anomaly": False, "crafted": True}],
            "ship": {"sensors_slot": {"name": "Legendary Sensors", "type": "sensors", "level": 113, "rarity": "legendary",
                                      "value": 6960, "pvp": True, "anomaly": False, "crafted": True}}}
    p = C.prefill(user)
    assert p["exploring_level"] == 114 and p["cat_level"] == 18 and p["dungeon_bonus"] == 29
    assert p["booster"] == {"level": 902, "tier": 16, "unlocked": True}
    assert len(p["items"]) == 1
    assert C.prefill(None) == {}


def test_crafting_ranking_key_and_top():
    listing = {"rankings": [{"key": "crafting_dungeon", "title": "Crafting dungeon runs", "scope": "squadron"},
                            {"key": "craftxp", "title": "Crafting XP", "scope": "player"},
                            {"key": "crafting", "title": "Crafting", "scope": "player"}]}
    assert C.crafting_ranking_key(listing) == "crafting"
    assert C.crafting_ranking_key({"rankings": [{"key": "lvl_craft", "title": "Crafting level"}]}) == "lvl_craft"
    assert C.crafting_ranking_key(None) is None

    class Api:
        def __init__(self): self.wanted = []
        def want(self, ep, every): self.wanted.append(ep)
        def get(self, ep):
            if ep == "/public/rankings":
                return 1.0, listing
            return 2.0, {"results": [{"user": "Top", "rank": 1, "value": {"magnitude1": 178}}]}
    api = Api()
    assert C.top_crafting(api) == {"level": 178, "user": "Top", "at": 2.0, "key": "crafting"}
    assert "/public/rankings/crafting" in api.wanted
    assert C.top_crafting(None) == {}
