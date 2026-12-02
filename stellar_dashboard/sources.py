"""Where game data comes from, and turning each source into the one shape the page reads.

Sources, best first:
  * ``window``: the Steam app's game window, read over its local DevTools port (live, every few seconds);
  * ``api``: the official public API with your key (any client: Steam app or browser; every 30 minutes);
  * a local proxy may be added later for live data from either client.

The page does not care which one answered: every source fills the same state dict, plus
``source`` and ``updated_at`` so the page can say where the numbers came from and how old they are.
"""
from __future__ import annotations

import time

SOURCE_NAMES = {"window": "Game window", "api": "Game API"}


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _secs(v):
    """Unix seconds (or milliseconds) to milliseconds, as the window source gives them."""
    v = _num(v)
    if v is None:
        return None
    return v if v > 1e11 else v * 1000


def _skill(levels: dict, word: str) -> dict:
    """Level and XP of one skill line from /user ``levels``, whatever its exact field names."""
    if not isinstance(levels, dict):
        return {}
    for k, v in levels.items():
        if word in k.lower():
            if isinstance(v, dict):
                pick = lambda *names: next((_num(v[n]) for n in names if _num(v.get(n)) is not None), None)
                return {"level": pick("level", "lvl"),
                        "xp": pick("current_xp", "currentXp", "xp", "current"),
                        "xp_target": pick("target_xp", "targetXp", "next", "target")}
            if _num(v) is not None and "level" in k.lower():
                out = {"level": v}
                for k2, v2 in levels.items():
                    if word in k2.lower() and "current" in k2.lower():
                        out["xp"] = _num(v2)
                    if word in k2.lower() and "target" in k2.lower():
                        out["xp_target"] = _num(v2)
                return out
    return {}


def lab_rows_from_api(user: dict, now_ms: float) -> list[dict]:
    """Lab rows from /user ``laboratory`` and ``labqueue``. Finish times are approximate (no claim times)."""
    queue = [q for q in user.get("labqueue") or [] if isinstance(q, dict)]
    by_building = {str(q.get("building")): q for q in queue}
    rows, seen = [], set()
    for b in user.get("laboratory") or []:
        if not isinstance(b, dict):
            continue
        name = b.get("building") or b.get("name") or b.get("type") or "?"
        ident = str(b.get("_id") or b.get("id") or name)
        q = by_building.get(ident) or by_building.get(str(name))
        seen.add(id(q))
        rows.append(_lab_row(ident, name, b.get("level"), q, now_ms))
    for i, q in enumerate((q for q in queue if id(q) not in seen), 1):
        name = str(q["building"]) if q.get("building") else f"Lab queue {i}"   # the API's queue items name no building
        rows.append(_lab_row(name, name, None, q, now_ms))
    rows.sort(key=lambda r: (not r["queued"], not r.get("built", True), r.get("remaining_s") or 0, r["name"]))
    return rows


def _lab_row(ident, name, level, q, now_ms):
    row = {"id": ident, "name": name, "level": level, "kind": "lab", "queued": bool(q),
           "built": not (isinstance(level, (int, float)) and level <= 0), "approx": True}
    if q:
        try:
            tick_ms = float(q["timer"]) * 1000
            total, done = int(q["total"]), int(q.get("done") or 0)
            finish = _secs(q["started"]) + total * tick_ms
            row.update({"total": total, "claimed": done, "tick_seconds": tick_ms / 1000, "finish_ms": finish,
                        "remaining_s": max(0.0, (finish - now_ms) / 1000),
                        "progress": min(1.0, max(0.0, 1 - (finish - now_ms) / max(1.0, total * tick_ms)))})
        except (KeyError, TypeError, ValueError):
            row["queue_unreadable"] = True
    return row


def state_from_user(user: dict, fetched_at: float, now: float | None = None) -> dict:
    """The page's game state from a /public/user ``data`` block."""
    now = now or time.time()
    cur = {k: v for k, v in (user.get("currency") or {}).items() if _num(v) is not None}
    mats = [{"name": m.get("name"), "quantity": m.get("quantity")} for m in user.get("materials") or []
            if isinstance(m, dict) and m.get("name")]
    levels = user.get("levels") or {}
    act = user.get("actions") or {}
    offline = _secs(act.get("offlineActionsExpiresAt"))
    node = act.get("currentNode") or {}
    battling = bool(act.get("currentNpc"))
    gathering = bool(not battling and isinstance(node, dict) and node.get("nodeType"))
    battle, gather = _skill(levels, "battl"), _skill(levels, "gather")
    craft, explore = _skill(levels, "craft"), _skill(levels, "explor")
    pets = [p for p in user.get("pet_slots") or [] if isinstance(p, dict)]
    boosts = user.get("globalBoosts") or {}
    timers = {
        "battle": dict(battle, active=battling, offline_until=offline if battling else None),
        "gather": dict(gather, active=gathering, offline_until=offline if gathering else None),
        "craft": dict(craft, active=False),
        "explore": dict(explore, travelling=False, engine_ready_at=None, fuel=None),
        "premium": {"active": bool(user.get("premium")), "end": None},
        "boosts": [{"name": b.get("name") or k, "end": _secs(b.get("timer") or b.get("end"))}
                   for k, b in (boosts.items() if isinstance(boosts, dict) else []) if isinstance(b, dict)],
        "boss": {"event": False, "joined": False, "fighting": False},
        "voyager": {},
    }
    base = user.get("base") or {}
    return {
        "ok": True, "connected": False, "source": "api", "updated_at": fetched_at,
        "route": None, "currency": cur, "materials": mats,
        "lab": {"buildings": [], "base": [], "queue": []},
        "lab_rows": lab_rows_from_api(user, now * 1000),
        "activity": {"gathering": gathering, "gathering_level": gather.get("level"), "battling": battling,
                     "battling_level": battle.get("level"), "offline_until": offline},
        "timers": timers,
        "pets": {"owned": None, "slots": len(pets),
                 "slotted": [{"name": (p.get("pet") or {}).get("name"), "level": _num((p.get("pet") or {}).get("level")),
                              "type": (p.get("pet") or {}).get("pet_type") or p.get("slot_type"),
                              "food": _num((p.get("pet") or {}).get("food")), "enabled": p.get("enabled") is not False,
                              "autofeed": False} for p in pets if isinstance(p.get("pet"), dict)]},
        "gameinfo": {"patch": None, "online": None, "ping": None, "maintenance": False},
        "username": user.get("username"),
        "stellarium": _num(base.get("stellarium")),
        "now": now * 1000,
    }


def pick(window: dict | None, api_state: dict | None) -> dict:
    """The state to show: the live window when it has your account, else the API, else the window's error."""
    if window and window.get("ok"):
        return dict(window, source="window")
    if api_state:
        out = dict(api_state)
        if window:
            out["window_why"] = window.get("why")
        return out
    return dict(window or {"connected": False, "why": "starting"}, source=None)
