"""Tab code must run unchanged in the exe and in a browser (GitHub Pages)."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("stellar_dashboard", "relic_planner", "squads", "crafts", "galaxymap", "squadstats", "craftlevels")
NOT_IN_BROWSER = {"subprocess", "socket", "multiprocessing", "webbrowser", "ctypes", "http.server",
                  "socketserver", "tkinter", "sqlite3"}
BANNED_CALLS = ("threading.Thread(", "Thread(target", "urlopen(", "time.sleep(")
# The few files that bridge to the exe or the browser.
ALLOWED = {
    "stellar_dashboard/tasks.py": {"threading.Thread(", "Thread(target", "time.sleep("},
    "stellar_dashboard/net.py": {"js"},
    "stellar_dashboard/server.py": {"webbrowser", "http.server"},
    "stellar_dashboard/api.py": {"ctypes", "time.sleep("},
}


def _files():
    for pkg in PACKAGES:
        for f in sorted((ROOT / pkg).rglob("*.py")):
            if "__pycache__" not in f.parts:
                yield f.relative_to(ROOT).as_posix(), f


def _imports(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            yield n.module


def test_tab_code_uses_only_the_standard_library_and_shared_helpers():
    problems = []
    for rel, f in _files():
        src = f.read_text(encoding="utf-8")
        ok = ALLOWED.get(rel, set())
        for mod in _imports(ast.parse(src)):
            top = mod.split(".")[0]
            if top in PACKAGES or top == "__future__":
                continue
            if top not in sys.stdlib_module_names and mod not in ok and top not in ok:
                problems.append(f"{rel}: imports {mod} (not in the standard library)")
            elif (mod in NOT_IN_BROWSER or top in NOT_IN_BROWSER) and mod not in ok and top not in ok:
                problems.append(f"{rel}: imports {mod} (not available in a browser)")
        for call in BANNED_CALLS:
            if call in src and call not in ok:
                problems.append(f"{rel}: uses {call} (use stellar_dashboard.tasks or stellar_dashboard.net)")
    assert not problems, "\n".join(problems)


def test_pages_build_has_every_tab():
    import zipfile
    import build_pages
    out = build_pages.build(ROOT / "build" / "site-test")
    names = zipfile.ZipFile(out / "app.zip").namelist()
    for pkg in PACKAGES:
        assert f"{pkg}/__init__.py" in names
    page = (out / "index.html").read_text(encoding="utf-8")
    assert page.index('src="boot.js"') < page.index("<body")
