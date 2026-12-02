"""Read-only game data: resources, lab queues, market prices and leaderboards."""
from __future__ import annotations

import threading
import time
from collections import deque

from . import cdp as cdplib
from .api import RANKINGS_EVERY, GameAPI, market_rows, minigame_rankings, ranking_board
from .capture import API_BASE, Capture, NoCapture
from .history import History
from .sources import lab_rows_from_api, pick, state_from_user

CURRENCIES = ["ammonia", "argon", "carbon", "cobalt", "copper", "dark_matter", "diamond", "emerald", "gold",
              "helium", "hydrogen", "methane", "nitrogen", "platinum", "ruby", "sapphire", "silicon", "silver",
              "sulfur", "water", "stellar_tokens", "credits", "cosmic_dust", "quantum_cores", "catalyst_parts"]
# Priced in credits, so credits itself has no market row.
MARKET_DEFAULT = [c for c in CURRENCIES if c != "credits"]

STATE_EXPR = r"""(()=>{
  let app=null; const root=document.querySelector('#q-app');
  if(root&&root.__vue_app__) app=root.__vue_app__;
  if(!app){for(const n of document.querySelectorAll('body *')){if(n.__vue_app__){app=n.__vue_app__;break}}}
  if(!app) return {ok:false,why:'no_app',route:location.hash||location.pathname};
  const pinia=app.config.globalProperties.$pinia;
  if(!pinia) return {ok:false,why:'no_pinia',route:location.hash||location.pathname};
  const s=pinia.state.value;
  const flat=o=>{const r={};if(!o)return r;for(const k in o){const v=o[k];if(v===null||['number','string','boolean'].includes(typeof v))r[k]=v}return r};
  const cur={}; const C=s.CurrencyStore||{};
  for(const k in C){if(typeof C[k]==='number')cur[k]=C[k]}
  const mats=((s.MaterialsStore||{}).materialsList||[]).map(m=>({name:m&&m.item&&m.item.name,quantity:m&&m.quantity})).filter(m=>m.name);
  const L=s.LaboratoryStore||{};
  const bld=b=>({id:b&&b._id,name:b&&(b.building||b.name),level:b&&b.level,flat:flat(b)});
  const lab={buildings:(L.buildings||[]).map(bld),base:(L.base||[]).map(bld),
             queue:(L.labQueue||[]).map(q=>({building:q.building,total:q.total,ticksClaimed:q.ticksClaimed||0,
                     timer:q.timer,multiplier:q.multiplier||1,lastClaimDate:q.lastClaimDate,flat:flat(q)}))};
  const G=s.GatherStore||{}, B=s.BattleStore||{}, K=s.CraftStore||{}, E=s.ExploreStore||{},
        P=s.PremiumStore||{}, GB=s.GlobalBoostsStore||{}, BS=s.GalaxyBossStore||{}, V=s.Voyager||{}, GS=s.GameStore||{};
  const num=v=>typeof v==='number'&&isFinite(v)?v:null;
  const voyager=V=>{const q=(V.queue||[]).filter(j=>j&&j.status!=='reached'), etas=q.map(j=>num(j.eta)).filter(x=>x);
    return {timer:num(V.timer),queue:q.length,next_eta:etas.length?Math.min(...etas):null,last_eta:etas.length?Math.max(...etas):null,
            dust:q.reduce((a,j)=>a+(num(j.cosmic_dust_reward)||0),0),fuel:num(V.current_fuel),fuel_max:num(V.max_fuel),
            max_jumps:num(V.max_jumps),reward_bonus:num(V.reward_bonus)};};
  const timers={
    battle:{active:!!B.isBattling,offline_until:num(B.offlineActionsExpiresAt),level:num(B.battling_level),
            xp:num(B.battling_current_xp),xp_target:num(B.battling_target_xp)},
    gather:{active:!!G.isGathering,offline_until:num(G.offlineActionsExpiresAt),level:num(G.gathering_level),
            xp:num(G.gathering_current_xp),xp_target:num(G.gathering_target_xp)},
    craft:{active:!!K.isCrafting,level:num(K.crafting_level),xp:num(K.crafting_current_xp),xp_target:num(K.crafting_target_xp)},
    explore:{travelling:!!E.isTravelling,engine_ready_at:E.engineCooldownLoaded===false?null:num(E.engineCooldown),
             fuel:num(E.current_fuel),level:num(E.exploring_level),
             xp:num(E.exploring_current_xp),xp_target:num(E.exploring_target_xp)},
    premium:{active:!!P.active,end:num(P.endDate)},
    boosts:(GB.currentBoosts||[]).map(b=>({name:b&&b.boost&&b.boost.name,end:num(b&&b.timer)})).filter(b=>b.name),
    boss:{event:!!BS.currentEvent,joined:!!BS.hasJoined,fighting:!!BS.fightInProgress},
    voyager:voyager(V)};
  const PS=s.PetsStore||{}, petById={};
  for(const p of PS.pets||[]) if(p&&p._id) petById[p._id]=p;
  const pets={owned:(PS.pets||[]).length, slots:(PS.petSlots||[]).length,
              slotted:(PS.petSlots||[]).filter(x=>x&&x.pet).map(x=>{const p=(typeof x.pet==='object'?x.pet:petById[x.pet])||{};
                return {name:p.name||null,level:num(p.level),type:p.pet_type||x.pet_type||null,food:num(p.food),
                        enabled:x.enabled!==false,autofeed:!!x.autofeed};})};
  const gameinfo={patch:typeof GS.patchVersion==='string'?GS.patchVersion:null,online:num(GS.playersOnline),
                  ping:num(GS.ping),maintenance:!!GS.maintenance};
  const activity={gathering:timers.gather.active,gathering_level:timers.gather.level,
                  battling:timers.battle.active,battling_level:timers.battle.level,
                  offline_until:timers.gather.offline_until||timers.battle.offline_until};
  return {ok:true,route:location.hash||location.pathname,currency:cur,materials:mats,lab,activity,timers,pets,gameinfo,now:Date.now()};
})()"""


MINIGAMES = ("stellar-defense", "stellar-doom", "stellar-highway")


def board_row(d: dict) -> dict:
    def row(e):
        if not e:
            return None
        m = e.get("metadata") or {}
        return {"username": e.get("username"), "score": e.get("score"),
                "rank": e.get("rank") if e.get("rank") is not None else e.get("position"),
                "wave": m.get("wave"), "kills": m.get("kills"),
                "seconds": next((m[k] for k in ("time", "seconds", "elapsed") if m.get(k) is not None), None),
                "when": e.get("relative_time")}
    return {"ok": True, "top": [row(e) for e in (d.get("results") or [])[:5]], "mine": row(d.get("myEntry")),
            "total": d.get("totalResults")}


def lab_rows(lab: dict, now_ms: float) -> list[dict]:
    """One row per lab or base building, with its queue's progress and finish time."""
    queues = {q.get("building"): q for q in lab.get("queue") or []}
    rows = []
    for kind in ("buildings", "base"):
        for b in lab.get(kind) or []:
            q = queues.get(b.get("id"))
            row = {"id": b.get("id"), "name": b.get("name") or "?", "level": b.get("level"),
                   "kind": "lab" if kind == "buildings" else "base", "queued": bool(q),
                   "built": not (isinstance(b.get("level"), (int, float)) and b.get("level") <= 0)}
            if q:
                try:
                    tick_ms = int(float(q["timer"]) / float(q.get("multiplier") or 1) * 1000)
                    left = max(0, int(q["total"]) - int(q.get("ticksClaimed") or 0))
                    finish = float(q["lastClaimDate"]) + left * tick_ms
                    done_ticks = min(left, int(max(0.0, now_ms - float(q["lastClaimDate"])) // max(1, tick_ms)))
                    row.update({"total": q["total"], "claimed": q.get("ticksClaimed") or 0,
                                "ready_to_claim": done_ticks, "multiplier": q.get("multiplier"),
                                "tick_seconds": tick_ms / 1000.0, "finish_ms": finish,
                                "remaining_s": max(0.0, (finish - now_ms) / 1000.0),
                                "progress": 1.0 - (max(0.0, finish - now_ms) / max(1.0, int(q["total"]) * tick_ms))})
                except (KeyError, TypeError, ValueError):
                    row["queue_unreadable"] = True
            rows.append(row)
    if not rows:  # queue entries for buildings the store did not list
        for q in queues.values():
            rows.append({"id": q.get("building"), "name": str(q.get("building")), "queued": True, "built": True})
    rows.sort(key=lambda r: (not r["queued"], not r.get("built", True), r.get("remaining_s") or 0, r["name"]))
    return rows


class GameReader(threading.Thread):
    """Reads your account from the game API in the background and keeps the latest data.

    The public dashboard uses only the game API. ``CDP = True`` lets it connect to the Steam
    app's DevTools port; ``LIVE_WINDOW = True`` then adds a live read of the game window, preferred over the API."""

    # The public build never connects to the game window's DevTools port: no window reads, no network capture.
    CDP = False
    LIVE_WINDOW = False
    # The Progress tab (net worth, income per hour, minigame leaderboards) is off in the public build for now.
    # Its leaderboards depend on the in-game Minigames Leaderboard page: wave, kill and time details are only
    # captured from the game window after you open that page in the game (the API rankings give score and rank only).
    # PROGRESS_TAB = True turns it back on and also restarts the leaderboard reads below.
    PROGRESS_TAB = False

    def __init__(self, *, port: int | None = None, user_data: str | None = None, interval: float = 5.0,
                 market_enabled: bool = True, data_dir=None):
        super().__init__(daemon=True)
        self.port_arg, self.user_data = port, user_data
        self.interval = interval
        self.market_enabled = market_enabled
        self.market_list = list(MARKET_DEFAULT)
        self.lock = threading.Lock()
        self.session: cdplib.Session | None = None
        self.port = None
        self.target = None
        self.data: dict = {"connected": False, "why": "starting"}
        self.market: dict = {}
        self.history: deque = deque(maxlen=720)   # (t, {currency: amount}) once a minute, 12 h
        self.slow = False                         # set by an add-on: read less often
        self.saved = History(data_dir) if data_dir else None
        self.leaderboards: dict = {}
        self.capture = Capture(port, user_data) if self.CDP else NoCapture()
        self.api = GameAPI(data_dir) if data_dir else None
        self._api_cache = (None, None)
        self.stop = threading.Event()

    # -- connection
    def _connect(self):
        if not self.CDP:
            raise cdplib.CDPError("This build does not read the game window")
        self.port = cdplib.find_port(self.user_data, self.port_arg)
        if not self.port:
            raise cdplib.CDPError("Stellar Odyssey is not running (no DevTools port found)")
        self.target = cdplib.pick_game_target(cdplib.page_targets(self.port))
        if not self.target:
            raise cdplib.CDPError("The game window was not found")
        self.session = cdplib.Session(self.target["webSocketDebuggerUrl"])

    def _session(self) -> cdplib.Session:
        if self.session is None or self.session.closed:
            self.session = None
            self._connect()
        return self.session

    def set_market_list(self, names: list[str]):
        clean = [n for n in names if n in CURRENCIES and n != "credits"]
        with self.lock:
            self.market_list = clean or list(MARKET_DEFAULT)

    # -- loop
    def _window_state(self, t0: float) -> dict:
        """One live read of the Steam app's game window, or why it could not be read."""
        try:
            s = self._session()
            state = s.evaluate(STATE_EXPR, timeout=3.0)
            if not isinstance(state, dict):
                raise cdplib.CDPError("unexpected reply from the game window")
            state.update(connected=True, port=self.port, target_title=self.target.get("title"), updated_at=t0)
            if state.get("ok"):
                state["lab_rows"] = lab_rows(state.get("lab") or {}, float(state.get("now") or t0 * 1000))
            return state
        except Exception as exc:
            if self.session is not None and self.session.closed:
                self.session = None
            return {"connected": False, "why": str(exc)}

    def _api_state(self, now: float) -> dict | None:
        if not self.api:
            return None
        at, user = self.api.user()
        if not user:
            return None
        if self._api_cache[0] != at:
            self._api_cache = (at, state_from_user(user, at, now))
        out = dict(self._api_cache[1])
        out["lab_rows"] = lab_rows_from_api(user, now * 1000)
        return out

    @property
    def live_window(self) -> bool:
        return bool(self.CDP and self.LIVE_WINDOW)

    def run(self):
        if self.CDP:
            self.capture.start()
        if self.api:
            self.api.start()
        last_hist = 0.0
        while not self.stop.is_set():
            t0 = time.time()
            try:
                window = self._window_state(t0) if self.live_window else None
                state = pick(window, self._api_state(t0))
                if not state.get("ok") and not window:
                    state["why"] = (("Waiting for the first game API read." if self.api.state().get("set")
                                     else "Add your game API key under API to see your account.") if self.api
                                    else "No data folder, so the game API is off.")
                if state.get("ok"):
                    stamp = state.get("updated_at") or t0
                    live = state.get("source") == "window"
                    if (live and t0 - last_hist >= 60) or (not live and stamp > last_hist):
                        self.history.append((stamp, dict(state.get("currency") or {}),
                                             {m["name"]: m["quantity"] for m in state.get("materials") or []}))
                        last_hist = stamp
                with self.lock:
                    self.data = state
                if state.get("ok") and self.market_enabled:
                    self._market_step(self.session if state.get("source") == "window" else None, t0)
                if self.PROGRESS_TAB:
                    self._board_step(self.session if state.get("source") == "window" else None, t0)
                if state.get("ok") and self.saved:
                    self.saved.maybe_record_skills(state.get("timers") or {})
                    total, by = self.worth(state)
                    if self.market_has_prices():
                        self.saved.maybe_record_worth(total, by)
            except Exception as exc:  # noqa: BLE001 - shown on the page
                with self.lock:
                    self.data = dict(self.data, why=str(exc))
            wait = self.interval * (3 if self.slow else 1)
            self.stop.wait(max(0.5, wait - (time.time() - t0)))

    def _market_step(self, s, now):
        """Prices from the game API's hourly market snapshot (best buy and sell per resource)."""
        _, body = self.api.get("/public/market") if self.api else (None, None)
        rows = market_rows(body) if body else {}
        for name in self.market_list:
            r = rows.get(name)
            if not r or r["at"] <= (self.market.get(name) or {}).get("at", 0):
                continue
            with self.lock:
                self.market[name] = r
            if self.saved:
                self.saved.record_price(name, r)

    def _board_step(self, s, now):
        keys = {}
        if self.api:
            self.api.want("/public/rankings", 86400)
            keys = minigame_rankings(self.api.get("/public/rankings")[1])
        me = (self.api.user()[1] or {}).get("username") if self.api else None
        for game in MINIGAMES:
            at, d = self.capture.get(f"/api/minigames/{game}/leaderboard")
            best = dict(board_row(d), at=at, source="window") if isinstance(d, dict) else None
            if game in keys:
                ep = f"/public/rankings/{keys[game]}"
                self.api.want(ep, RANKINGS_EVERY)
                api_at, body = self.api.get(ep)
                b = ranking_board(body, me)
                if b and (not best or (api_at or 0) > best["at"]):
                    best = dict(b, at=api_at)
            if best and best["at"] > (self.leaderboards.get(game) or {}).get("at", 0):
                with self.lock:
                    self.leaderboards[game] = best

    def bid(self, name: str):
        m = self.market.get(name) or {}
        return m["buy"][0]["price"] if m.get("ok") and m.get("buy") else None

    def market_has_prices(self) -> bool:
        return sum(1 for v in self.market.values() if v.get("ok")) >= max(1, len(self.market_list) // 2)

    def worth(self, state: dict):
        """Total value in credits: credits plus every resource at its best buy order."""
        by = {}
        for k, v in (state.get("currency") or {}).items():
            if not isinstance(v, (int, float)):
                continue
            price = 1.0 if k == "credits" else self.bid(k)
            if price:
                by[k] = v * price
        return sum(by.values()), by

    # -- views
    def rates(self) -> dict:
        """Change per hour over the last hour (or what history there is, at least 10 minutes)."""
        if len(self.history) < 2:
            return {}
        t1, cur1, mat1 = self.history[-1]
        old = next((h for h in self.history if t1 - h[0] <= 3600), self.history[0])
        t0, cur0, mat0 = old
        hours = (t1 - t0) / 3600.0
        if hours < 1 / 6:
            return {}
        out = {}
        for a, b in ((cur0, cur1), (mat0, mat1)):
            for k, v in b.items():
                if isinstance(v, (int, float)) and isinstance(a.get(k), (int, float)):
                    out[k] = (v - a[k]) / hours
        return out

    def snapshot(self) -> dict:
        with self.lock:
            data = dict(self.data)
            market = {k: dict(v) for k, v in self.market.items()}
            mlist = list(self.market_list)
            boards = {k: dict(v) for k, v in self.leaderboards.items()}
        rates = self.rates()
        income = {}
        for k, r in rates.items():
            price = 1.0 if k == "credits" else self.bid(k)
            if price and r:
                income[k] = r * price
        out = {"game": data, "market": {"rows": market, "enabled": self.market_enabled, "list": mlist},
               "rates": rates, "income": income, "leaderboards": boards,
               "api": self.api.state() if self.api else None, "live_window": self.live_window, "cdp": self.CDP,
               "progress_tab": self.PROGRESS_TAB}
        if self.saved:
            out["skills"] = self.saved.skill_view(data.get("timers") or {})
            out["trends"] = self.saved.price_trends()
            out["worth"] = self.saved.worth_view()
        return out
