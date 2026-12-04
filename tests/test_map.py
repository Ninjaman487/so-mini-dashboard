from galaxymap import galaxymap as g


def test_starters_sit_on_the_steam_grid():
    assert {(x, y) for _, _, x, y in g.STARTERS} == {(x, y) for x in (875, 3500, 6125) for y in (875, 3500, 6125)}


def _user():
    return {"squadron": {"name": "Mine"},
            "currentSystem": {"name": "Home", "coordinate_x": 3500, "coordinate_y": 3500, "starter": True},
            "squadronSpaceStations": [{"name": "A", "range": 2, "portal": 1,
                                       "system": {"name": "S", "coordinate_x": 100, "coordinate_y": 100}}]}


def test_build_from_api_answers():
    stations = {"stations": [{"name": "A", "squadron": "Mine", "x": 100, "y": 100, "z": 1},
                             {"name": "B", "squadron": "Them", "x": 5, "y": 6, "z": 1}]}
    dungeons = {"dungeons": [
        {"name": "Stellar ruins", "type": "special", "resetsAt": 2000,
         "system": {"name": "F", "coordinate_x": 200, "coordinate_y": 100}},
        {"name": "Obsidian bastion", "type": "battling", "resetsAt": 2000,
         "system": {"name": "E", "coordinate_x": 111, "coordinate_y": 100}}]}
    v = g.build(_user(), stations, dungeons, now=1000)
    assert v["stations"][0]["range_ly"] == 120 and v["stations"][0]["portal"] == 1
    assert [o["name"] for o in v["others"]] == ["B"] and v["others_squadrons"] == 1
    first, second = v["entrances"]
    assert first["name"] == "Obsidian Bastion" and first["station"]["ok"] and round(first["station"]["dist"]) == 110
    assert second["name"] == "Stellar Ruins" and not second["station"]["ok"]
    assert first["resets_in"] == 1000
    assert v["ship"]["starter"] == {"name": "Sun", "dist": 0}


def test_nothing_read_yet():
    v = g.build(None, None, None)
    assert v["ok"] and v["stations"] == [] and v["others"] == [] and v["entrances"] == []
    assert not v["entrances_known"] and not v["others_known"] and v["ship"] is None
