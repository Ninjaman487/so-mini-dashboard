"""The dashboard inside a browser page: the same add-ons and reader, driven by ticks instead of threads."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qsl

from . import tasks
from .addons import AddonContext
from .app import App, builtin_addons, make_parser
from .game import GameReader

_app: App | None = None


def start(home: str = "/data") -> None:
    global _app
    addons = builtin_addons()
    args = make_parser(addons).parse_args([])
    home_path = Path(home)
    reader = GameReader(interval=args.poll, market_enabled=not args.no_market,
                        data_dir=home_path / "dashboard", args=args)
    ctx = AddonContext(args, reader, home_path)
    for a in addons:
        a.start(ctx)
    if reader.api:
        tasks.every(5, reader.api.step, name="game-api")
    tasks.every(args.poll, reader.step, name="reader")
    _app = App(reader, addons)


def handle(method: str, url: str, body: str = "") -> list:
    """``[status, content type, text]`` for one request from the page."""
    path, _, qs = url.partition("?")
    if method == "POST":
        try:
            data = json.loads(body or "{}")
        except ValueError:
            data = {}
        out, ctype, code = _app.post(path, data if isinstance(data, dict) else {})
    else:
        out, ctype, code = _app.get(path, dict(parse_qsl(qs)))
    return [code, ctype, out.decode("utf-8") if isinstance(out, bytes) else str(out)]


def tick() -> int:
    return tasks.tick()
