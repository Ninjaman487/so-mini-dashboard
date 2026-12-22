"""Build site/ for GitHub Pages: the same page and Python code, run in the browser."""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGES = ("stellar_dashboard", "relic_planner", "squads", "crafts", "galaxymap", "squadstats", "craftlevels")


def build(out: Path = ROOT / "site") -> Path:
    from stellar_dashboard.app import build_page, builtin_addons
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        shutil.rmtree(f) if f.is_dir() else f.unlink()
    page = build_page("browser", builtin_addons())
    page = re.sub(r"(<head[^>]*>)", r'\1\n<script src="boot.js"></script>', page, count=1)
    (out / "index.html").write_text(page, encoding="utf-8")
    with zipfile.ZipFile(out / "app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for pkg in PACKAGES:
            for f in sorted((ROOT / pkg).rglob("*")):
                if f.suffix in (".py", ".html") and "__pycache__" not in f.parts:
                    z.write(f, f.relative_to(ROOT).as_posix())
    for f in ("boot.js", "worker.js"):
        shutil.copy(ROOT / "web" / f, out / f)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build())
