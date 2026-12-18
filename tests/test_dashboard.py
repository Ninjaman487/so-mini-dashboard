import pytest

from stellar_dashboard import game

def test_no_action_calls_in_dashboard_code():
    import pathlib
    root = pathlib.Path(game.__file__).parents[1]
    src = "".join(p.read_text(encoding="utf-8") for d in ("stellar_dashboard", "relic_planner")
                  for p in (root / d).glob("*.py") if p.name != "net.py")
    src += "".join(p.read_text(encoding="utf-8") for p in (root / "squads").glob("*.py"))
    src += "".join(p.read_text(encoding="utf-8") for p in (root / "crafts").glob("*.py"))
    for word in ("sendMessage(", ".sendMessage", "Input.dispatch", "Debugger.setBreakpoint", "fetch(", "XMLHttpRequest"):
        assert word not in src


def test_skill_view_counts_xp_across_a_level_up(tmp_path, monkeypatch):
    from stellar_dashboard import history
    h = history.History(tmp_path)
    t = [10_000.0]
    monkeypatch.setattr(history.time, "time", lambda: t[0])
    for lvl, xp, target in ((5, 800, 1000), (6, 300, 1200)):
        h.maybe_record_skills({"battle": {"level": lvl, "xp": xp, "xp_target": target, "active": True}})
        t[0] += 1800
    view = h.skill_view({"battle": {"level": 6, "xp": 300, "xp_target": 1200, "active": True}})["battle"]
    # 200 to finish level 5, then 300 into level 6, over half an hour
    assert view["xp_per_hour"] == 1000
    assert round(view["eta_s"]) == 900 * 3.6
    assert history.History(tmp_path).skills.last()["battle"] == [6, 300, 1200]


def test_price_trends_and_worth(tmp_path, monkeypatch):
    from stellar_dashboard import history
    h = history.History(tmp_path)
    t = [200_000.0]
    monkeypatch.setattr(history.time, "time", lambda: t[0])
    for bid in (100, 110):
        h.record_price("cobalt", {"ok": True, "buy": [{"price": bid}], "sell": []})
        h.maybe_record_worth(bid * 10, {"cobalt": bid * 10})
        t[0] += history.DAY
    t[0] -= history.DAY
    tr = h.price_trends()["cobalt"]
    assert abs(tr["change_24h"] - 0.1) < 1e-9 and tr["low"] == 100
    assert h.worth_view()["change_24h"] == 100


def test_addon_hooks_extend_page_state_and_routes():
    from stellar_dashboard import server
    from stellar_dashboard.addons import Addon

    class Extra(Addon):
        def state(self):
            return {"extra": 1}

        def handle_get(self, path, query):
            return (b"hi", "text/plain", 200) if path == "/api/extra" else None

        def page(self):
            return "<script>/*extra*/</script>"

    page = server.build_page("tok", [Extra()])
    assert page.index("/*extra*/") < page.index("</body>") and '"tok"' in page
    assert server.build_page("tok") .count("/*extra*/") == 0
    assert Extra().handle_get("/api/other", {}) is None


def test_update_check_compares_versions_numerically():
    from stellar_dashboard.update import UpdateCheck, parse
    assert parse("v1.10.0") > parse("1.9.3")
    u = UpdateCheck("1.0.0", enabled=False)
    assert not u.state()["newer"]
    u.latest = "v1.0.1"
    assert u.state()["newer"]
    u.latest = "v1.0.0"
    assert not u.state()["newer"]


def test_api_market_rows_take_the_newest_hour():
    from stellar_dashboard.api import market_rows
    rows = market_rows({"orders": [{"currency": "dark matter", "prices": [{"hour": 100, "buy": 1, "sell": 2},
                                                                         {"hour": 200, "buy": 3, "sell": 4}]},
                                   {"currency": "gold", "prices": []}]})
    assert rows == {"dark_matter": {"ok": True, "at": 200.0, "source": "api",
                                    "buy": [{"price": 3}], "sell": [{"price": 4}]}}


def test_api_key_is_saved_protected_and_removed(tmp_path):
    from stellar_dashboard.api import KeyFile
    k = KeyFile(tmp_path / "api_key")
    k.save("secret-123")
    assert b"secret-123" not in (tmp_path / "api_key").read_bytes() or __import__("os").name != "nt"
    assert KeyFile(tmp_path / "api_key").load() == "secret-123"
    k.save(None)
    assert k.load() is None
