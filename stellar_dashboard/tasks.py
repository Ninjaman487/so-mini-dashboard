"""Background work that runs the same way in the exe (threads) and in a browser (ticks)."""
from __future__ import annotations

import sys
import threading
import time

BROWSER = sys.platform == "emscripten"
_jobs: list[list] = []
_queue: list[tuple] = []


def every(seconds: float, fn, name: str = "job"):
    """Call ``fn()`` now and then every ``seconds``."""
    if BROWSER:
        _jobs.append([fn, float(seconds), 0.0])
        return

    def loop():
        while True:
            try:
                fn()
            except Exception:  # noqa: BLE001 - keep the loop alive
                pass
            time.sleep(seconds)
    threading.Thread(target=loop, daemon=True, name=name).start()


def later(fn, *args, name: str = "task"):
    """Run ``fn(*args)`` once, off the request that asked for it."""
    if BROWSER:
        _queue.append((fn, args))
    else:
        threading.Thread(target=fn, args=args, daemon=True, name=name).start()


def tick(now: float | None = None) -> int:
    """Browser only: run queued work and every job that is due. Returns how many ran."""
    now = now or time.time()
    n = 0
    while _queue:
        fn, args = _queue.pop(0)
        n += 1
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            pass
    for job in _jobs:
        if now >= job[2]:
            job[2] = now + job[1]
            n += 1
            try:
                job[0]()
            except Exception:  # noqa: BLE001
                pass
    return n
