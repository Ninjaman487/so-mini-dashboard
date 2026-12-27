"""Relics earned per day and per run, from the game API's lifetime counters.

The API has no solo dungeon logs, but /public/user ``statistics`` keeps two running totals:
``soloDungeonRuns`` and ``relicsEarned``. Each read saves them; when the run count goes up between
two reads, the relics counter went up by what those runs paid. The entrance that turned to "ran"
around then says which run it was, so the relics the plan predicted for it can be set beside them.

A run is only seen at the next read (every 30 minutes), so two runs between reads show as one row.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEEP_DAYS = 60
MAX_RUNS = 3          # runs per UTC day
RECENT = 6           # the game starts a run 10 levels below the median of your last six clears
SLACK = 1900          # seconds: /solodungeons and /user are read separately, up to one read apart


def counters(user: dict | None) -> dict | None:
    """The solo totals from a /public/user answer, or None when the API leaves them out."""
    st = (user or {}).get("statistics") or {}
    runs, relics = st.get("soloDungeonRuns"), st.get("relicsEarned")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (runs, relics)):
        return None
    out = {"runs": int(runs), "relics": int(relics)}
    if isinstance(st.get("dungeonHighestLevel"), (int, float)):
        out["highest"] = int(st["dungeonHighestLevel"])
    boost = ((user or {}).get("skills") or {}).get("dungeon_reward_boost")
    if isinstance(boost, (int, float)) and not isinstance(boost, bool):
        out["boost"] = boost
    return out


def _day(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).date().isoformat()


def _midnight(t: float) -> float:
    d = datetime.fromtimestamp(t, timezone.utc)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()


class Ledger:
    """Saved readings of the counters. A new reading is kept only when a counter changed; otherwise the
    last one's ``seen`` time moves on, so it is known the totals held until then. Beside them: when
    each entrance was first seen as ran, and the plan's figures for entrances not yet run."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self.snaps: list[dict] = []
        self.ran: dict[str, float] = {}
        self.preds: dict[str, dict] = {}
        if self.path and self.path.exists():
            try:
                doc = json.loads(self.path.read_text(encoding="utf-8"))
                self.snaps, self.ran, self.preds = doc.get("snaps") or [], doc.get("ran") or {}, doc.get("preds") or {}
            except (OSError, ValueError, AttributeError):
                pass

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"snaps": self.snaps, "ran": self.ran, "preds": self.preds},
                                            separators=(",", ":")), encoding="utf-8")
        except OSError:
            pass

    def note(self, at: float | None, c: dict | None, dungeons: list[dict] | None = None,
             dungeons_at: float | None = None) -> bool:
        """Add one API read: ``at`` is when /public/user answered, ``dungeons_at`` when /public/solodungeons did."""
        changed = False
        first = not self.snaps
        for d in dungeons or []:
            i = d.get("_id")
            if i and d.get("already_ran") and i not in self.ran:
                # Entrances already run when the tracker starts belong to no run it can see.
                self.ran[i] = 0 if first else (dungeons_at or at or time.time())
                p = self.preds.setdefault(i, {"at": dungeons_at or at or time.time()})
                p.setdefault("reward_modifier", d.get("reward_modifier") or 0)
                p.setdefault("system", (d.get("system") or {}).get("name"))
                changed = True
        if c and at:
            last = self.snaps[-1] if self.snaps else None
            if last and at <= last["seen"]:
                pass                                   # the same /user answer again
            elif last and last["runs"] == c["runs"] and last["relics"] == c["relics"]:
                last["seen"], changed = at, True
            else:
                self.snaps.append({"t": at, "seen": at, **c})
                changed = True
        if changed:
            cut = (at or time.time()) - KEEP_DAYS * 86400
            self.snaps = [s for s in self.snaps if s["seen"] >= cut] or self.snaps[-1:]
            self.ran = {k: v for k, v in self.ran.items() if v == 0 or v >= cut}
            self.preds = {k: v for k, v in self.preds.items() if (v.get("at") or 0) >= cut}
            self._save()
        return changed

    def predict(self, rows: list[dict], at: float | None = None) -> None:
        """Keep the plan's latest figures for the entrances not yet run."""
        changed = False
        for r in rows or []:
            i = r.get("id")
            if not i or not r.get("usable") or r.get("relics") is None or i in self.ran:
                continue
            p = {"relics": r.get("relics"), "highest": r.get("highest"), "system": r.get("system"),
                 "reward_modifier": r.get("reward_modifier")}
            old = self.preds.get(i) or {}
            if any(old.get(k) != v for k, v in p.items()):
                self.preds[i] = {**p, "at": at or time.time()}
                changed = True
        if changed:
            self._save()

    def runs_today(self, now: float | None = None) -> int | None:
        """Runs since midnight UTC, when the readings span midnight without a gap that hides a run."""
        if not self.snaps:
            return None
        mid = _midnight(now or time.time())
        before = [s for s in self.snaps if s["t"] < mid]
        if not before:
            return None
        base = before[-1]
        if base["seen"] < mid:
            # No read confirmed the totals at midnight: a change after it may be from before midnight.
            return None
        return max(0, min(MAX_RUNS, self.snaps[-1]["runs"] - base["runs"]))

    def summary(self, days: int = 14, now: float | None = None) -> dict:
        return summary(self.snaps, self.ran, self.preds, days=days, now=now)

    def recent_clears(self) -> list[int]:
        """The last clear of each of your last six runs, worked out from what each run paid. Empty when
        any of the six is unknown (two runs between reads, or a run before the first read): older clears
        would give a start level from before the runs that were missed."""
        need = min(RECENT, self.snaps[-1]["runs"]) if self.snaps else 0
        rows = found_runs(self.snaps, self.ran, self.preds)[-need:] if need else []
        if len(rows) < need or any(not r.get("top") for r in rows):
            return []
        return [r["top"] for r in rows]

    def runs_after(self, at: float) -> tuple[int, int]:
        """(runs made after ``at`` for certain, runs that may have been made before or after it)."""
        sure = maybe = 0
        for prev, cur in zip(self.snaps, self.snaps[1:]):
            n = max(0, cur["runs"] - prev["runs"])
            if prev["seen"] >= at:
                sure += n
            elif cur["t"] > at:
                maybe += n
        return sure, maybe


def _per_level(level: int, reward_modifier: float, boost: float) -> int:
    from .relic_model import relics_for_level
    return relics_for_level(level, reward_modifier, boost)


def levels_from_relics(relics: int, reward_modifier: float, boost: float, highest: int) -> list[tuple[int, int]]:
    """Every (first level, last level cleared) run that pays exactly ``relics``, up to ``highest``.
    A level pays floor(2.2 x level x (1 + reward%/100) x (1 + boost%/100)) and the failed one nothing."""
    out = []
    pay = [0] + [_per_level(lv, reward_modifier, boost) for lv in range(1, highest + 1)]
    for first in range(1, highest + 1):
        total = 0
        for last in range(first, highest + 1):
            total += pay[last]
            if total >= relics:
                if total == relics:
                    out.append((first, last))
                break
    return out


def _start(recent: list[int], highest: int | None) -> int | None:
    from .formulas import starting_level
    known = recent[-RECENT:] if len(recent) >= RECENT else None
    if not known and not highest:
        return None
    return starting_level(known, highest or 0)


def found_runs(snaps: list[dict], ran: dict | None = None, preds: dict | None = None) -> list[dict]:
    """The runs found between readings, oldest first: what they paid, the entrance and prediction when
    known, and the levels they went through (``start``, ``top``) when the relics pin them down."""
    preds = preds or {}
    # Entrances in the order they turned to ran, each given to the first run found near that time.
    queue = sorted((t, i) for i, t in (ran or {}).items() if t)
    runs, recent = [], []
    for prev, cur in zip(snaps, snaps[1:]):
        n, got = cur["runs"] - prev["runs"], cur["relics"] - prev["relics"]
        if n <= 0 or got < 0:
            continue
        lo, hi = prev["seen"] - SLACK, cur["t"] + SLACK
        queue = [(t, i) for t, i in queue if t > lo]
        mine = [i for t, i in queue if t <= hi][:n]
        queue = [(t, i) for t, i in queue if i not in mine]
        known = [preds[i] for i in mine if i in preds]
        one = known[0] if n == 1 and known else {}
        row = {"t": cur["t"], "after": prev["seen"], "runs": n, "relics": got,
               "predicted": (sum(p["relics"] for p in known)
                             if len(known) == n and all(p.get("relics") is not None for p in known) else None),
               "system": one.get("system"), "reward_modifier": one.get("reward_modifier"),
               "predicted_top": one.get("highest"), "start": None, "top": None}
        boost, highest = cur.get("boost"), cur.get("highest")
        # Only with the entrance's Reward Bonus known: guessing it picks wrong levels too often.
        if n == 1 and got > 0 and boost is not None and highest and one.get("reward_modifier") is not None:
            est = _start(recent, prev.get("highest") or highest)
            cands = levels_from_relics(got, one["reward_modifier"], boost, highest)
            if cands:
                s, t = min(cands, key=lambda c: abs(c[0] - (est or c[0])))
                row.update(start=s, top=t)
                recent.append(t)
        if row["top"] is None:
            recent = []          # a gap: the clears before it are no longer your last ones
        runs.append(row)
    return runs


def summary(snaps: list[dict], ran: dict | None = None, preds: dict | None = None,
            days: int = 14, now: float | None = None) -> dict:
    """Per-day relics and the runs found between readings, newest first."""
    now = now or time.time()
    today = datetime.fromtimestamp(now, timezone.utc).date()
    per_day = {(today - timedelta(days=i)).isoformat(): 0 for i in range(days)}
    runs = found_runs(snaps, ran, preds)
    for r in runs:
        day = _day(r["t"])
        if day in per_day:
            per_day[day] += r["relics"]
    runs = runs[::-1]
    week_from = (today - timedelta(days=6)).isoformat()
    matched = [r for r in runs if r["predicted"]]
    last = snaps[-1] if snaps else {}
    return {"per_day": sorted(per_day.items()), "today": per_day[today.isoformat()],
            "last_7_days": sum(v for d, v in per_day.items() if d >= week_from),
            "runs": runs[:20], "matched": len(matched),
            "actual_vs_predicted": (sum(r["relics"] for r in matched) / max(1, sum(r["predicted"] for r in matched))
                                    if matched else None),
            "since": snaps[0]["t"] if snaps else None, "lifetime_relics": last.get("relics"),
            "lifetime_runs": last.get("runs"), "complete": len(snaps) > 1}
