"""Solo dungeon replays for the Dungeons tab's replay player. Read-only.

A replay holds one snapshot per round for every room of every level. compact() keeps only
what the player shows, so a run is a few KB instead of a few MB.
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from . import cdp as cdplib
from .reader import API_BASE

ONE_EXPR = r"""(async()=>{
  const r=await fetch(%(base)s+'/api/dungeons/solodungeonreplay/'+encodeURIComponent(%(id)s),{credentials:'include',method:'GET'});
  if(!r.ok) return {ok:false,why:'replay '+r.status};
  return {ok:true,replay:await r.json()};
})()"""

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _target(sd: dict, kind: str):
    """(value, total, label) for a room's goal: enemy HP left, or progress so far."""
    if kind in ("battle", "boss") or (sd.get("boss_total_hp") or 0) > 0:
        tot = sd.get("boss_total_hp") or 0
        return max(0, sd.get("boss_hp") or 0), tot, "Enemy HP"
    if kind == "gather":
        return sd.get("node_amount") or 0, sd.get("total_node_amount") or 0, "Gathered"
    if kind == "craft":
        return sd.get("forge_amount") or 0, sd.get("total_forge_amount") or 0, "Crafted"
    if kind == "explore":
        return sd.get("explore_amount") or 0, sd.get("total_explore_amount") or 0, "Explored"
    return 0, 0, ""


def compact(replay: dict) -> dict:
    """Levels, rooms and one frame per round, in play order.

    Frame: [level index, room index, round, hp, max hp, done, total, your hit, enemy hit]."""
    levels, frames = [], []
    relics = 0
    for li, lv in enumerate(replay.get("steps") or []):
        rooms = []
        for ri, room in enumerate(lv.get("steps") or []):
            kind = room.get("type") or "?"
            label = ""
            for sn in room.get("snapshots") or []:
                sd = sn.get("step_data") or {}
                pl = (sd.get("players") or [{}])[0] or {}
                done, total, label = _target(sd, kind)
                frames.append([li, ri, sn.get("current_tick") or 0, pl.get("hp") or 0, pl.get("maxhp") or 0,
                               done, total, sd.get("playersDamage") or 0, sd.get("boss_dmg") or 0])
            rooms.append({"type": kind, "status": room.get("status") or "", "goal": label})
        rw = lv.get("rewards") or {}
        relics += rw.get("dungeon_relics") or 0
        levels.append({"level": lv.get("level"), "rooms": rooms, "cleared": lv.get("steps_cleared") or 0,
                       "relics": rw.get("dungeon_relics") or 0, "relics_total": relics,
                       "powers": {k.replace("_power", ""): v for k, v in rw.items() if k.endswith("_power")}})
    rw = replay.get("rewards") or {}
    loot = rw.get("loot")
    loot = loot if isinstance(loot, list) else [loot] if isinstance(loot, dict) else []
    stats = replay.get("run_stats") or {}
    return {
        "id": replay.get("_id"), "completed_at": replay.get("completedAt"),
        "start": replay.get("starting_level"), "end": replay.get("level"),
        "reward_modifier": replay.get("reward_modifier"), "difficulty_modifier": replay.get("difficulty_modifier"),
        "weakness": replay.get("boss_weakness"), "levels": levels, "frames": frames,
        "relics": rw.get("dungeon_relics") or relics,
        "powers": {k.replace("_power", ""): v for k, v in rw.items() if k.endswith("_power")},
        "loot": [{"name": str(x.get("name") or "?").replace("_", " "), "amount": x.get("amount") or 0}
                 for x in loot if isinstance(x, dict)],
        "damage_done": stats.get("damageDone"), "damage_taken": stats.get("damageTaken"),
        "radiation_taken": stats.get("radiationTaken"),
    }


def run_list(logs: list[dict]) -> list[dict]:
    """Recent runs that have an id, newest first."""
    out = []
    for lg in logs or []:
        if not lg.get("_id"):
            continue
        out.append({"id": lg["_id"], "completed_at": lg.get("completedAt"), "start": lg.get("starting_level"),
                    "end": lg.get("level"), "relics": (lg.get("rewards") or {}).get("dungeon_relics")})
    out.sort(key=lambda r: r.get("completed_at") or 0, reverse=True)
    return out


class ReplayCache:
    """Replays never change, so each one is read from the game once and kept on disk."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def path(self, log_id: str) -> Path:
        return self.folder / f"{log_id}.json"

    def raw_path(self, log_id: str) -> Path:
        return self.folder / f"{log_id}.raw.json.gz"

    def _store(self, raw: dict) -> dict:
        view = compact(raw)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path(raw["_id"]).write_text(json.dumps(view, separators=(",", ":")), encoding="utf-8")
        with gzip.open(self.raw_path(raw["_id"]), "wt", encoding="utf-8") as f:
            json.dump(raw, f, separators=(",", ":"))
        return view

    def get(self, log_id: str, fetch) -> dict:
        if not _ID.match(log_id or ""):
            raise ValueError("bad replay id")
        p = self.path(log_id)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        raw = fetch(log_id)
        raw.setdefault("_id", log_id)
        return self._store(raw)

    def raw(self, log_id: str, fetch) -> Path:
        """The full replay file (what the game view plays), read from the game if it is not kept yet."""
        if not _ID.match(log_id or ""):
            raise ValueError("bad replay id")
        if not self.raw_path(log_id).exists():
            raw = fetch(log_id)
            raw.setdefault("_id", log_id)
            self._store(raw)
        return self.raw_path(log_id)

    def add_raw(self, items: list[dict]) -> int:
        """Store replays saved with --save-replays ([{log, replay}, ...])."""
        n = 0
        self.folder.mkdir(parents=True, exist_ok=True)
        for it in items or []:
            rp = it.get("replay") if isinstance(it, dict) else None
            if isinstance(rp, dict) and rp.get("_id") and _ID.match(rp["_id"]) and not self.raw_path(rp["_id"]).exists():
                self._store(rp)
                n += 1
        return n

    def known(self) -> list[dict]:
        out = []
        for p in self.folder.glob("*.json"):
            if p.name.endswith(".raw.json"):
                continue
            try:
                v = json.loads(p.read_text(encoding="utf-8"))
                out.append({"id": v["id"], "completed_at": v.get("completed_at"), "start": v.get("start"),
                            "end": v.get("end"), "relics": v.get("relics")})
            except Exception:  # noqa: BLE001 - skip unreadable cache files
                continue
        return out


def fetch_replay(log_id: str, port: int | None = None, user_data: str | None = None) -> dict:
    p = cdplib.find_port(user_data, port)
    if not p:
        raise cdplib.CDPError("Stellar Odyssey is not running (no DevTools port found)")
    target = cdplib.pick_game_target(cdplib.page_targets(p))
    if not target:
        raise cdplib.CDPError("The game window was not found")
    s = cdplib.Session(target["webSocketDebuggerUrl"])
    try:
        data = s.evaluate(ONE_EXPR % {"base": json.dumps(API_BASE), "id": json.dumps(log_id)}, timeout=60.0)
    finally:
        s.close()
    if not isinstance(data, dict) or not data.get("ok"):
        raise cdplib.CDPError((data or {}).get("why") if isinstance(data, dict) else "Could not read the replay")
    return data["replay"]
