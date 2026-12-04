"""Read-only game data from the game API: resources, lab queues, market prices and leaderboards."""
from __future__ import annotations

import threading
import time
from collections import deque

from .api import RANKINGS_EVERY, GameAPI, market_rows, minigame_rankings, ranking_board
from .history import History
from .sources import lab_rows_from_api, pick, state_from_user

API_BASE = "https://steamgame.stellarodyssey.app"

CURRENCIES = ["ammonia", "argon", "carbon", "cobalt", "copper", "dark_matter", "diamond", "emerald", "gold",
              "helium", "hydrogen", "methane", "nitrogen", "platinum", "ruby", "sapphire", "silicon", "silver",
              "sulfur", "water", "stellar_tokens", "credits", "cosmic_dust", "quantum_cores", "catalyst_parts"]
# Priced in credits, so credits itself has no market row.
MARKET_DEFAULT = [c for c in CURRENCIES if c != "credits"]

MINIGAMES = ("stellar-defense", "stellar-doom", "stellar-highway")




class GameReader(threading.Thread):
    """Reads your account from the game API in the background and keeps the latest data.

    A subclass may add a live source by overriding ``_live_state``; its state is preferred over the API's
    when it has your account."""

    # The Progress tab (net worth, income per hour, minigame leaderboards) is off for now: the game API's
    # rankings give score and rank only, without the wave, kill and time details. PROGRESS_TAB = True turns it
    # back on, with the leaderboard reads below.
    PROGRESS_TAB = False

    def __init__(self, *, interval: float = 5.0, market_enabled: bool = True, data_dir=None, args=None):
        super().__init__(daemon=True)
        self.args = args                          # the dashboard's parsed options, for subclasses
        self.interval = interval
        self.market_enabled = market_enabled
        self.market_list = list(MARKET_DEFAULT)
        self.lock = threading.Lock()
        self.data: dict = {"connected": False, "why": "starting"}
        self.market: dict = {}
        self.history: deque = deque(maxlen=720)   # (t, {currency: amount}) once a minute, 12 h
        self.slow = False                         # set by an add-on: read less often
        self.saved = History(data_dir) if data_dir else None
        self.leaderboards: dict = {}
        self.api = GameAPI(data_dir) if data_dir else None
        self._api_cache = (None, None)
        self._last_hist = 0.0
        self.stop = threading.Event()

    def set_market_list(self, names: list[str]):
        clean = [n for n in names if n in CURRENCIES and n != "credits"]
        with self.lock:
            self.market_list = clean or list(MARKET_DEFAULT)

    # -- loop
    def _live_state(self, t0: float) -> dict | None:
        """A live source's state, or None. The dashboard itself has none."""
        return None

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

    def run(self):
        if self.api:
            self.api.start()
        while not self.stop.is_set():
            t0 = time.time()
            self.step(t0)
            wait = self.interval * (3 if self.slow else 1)
            self.stop.wait(max(0.5, wait - (time.time() - t0)))

    def step(self, t0: float | None = None):
        """One read: account state, prices and saved history."""
        t0 = t0 or time.time()
        last_hist = self._last_hist
        try:
            live_state = self._live_state(t0)
            state = pick(live_state, self._api_state(t0))
            if not state.get("ok") and not live_state:
                state["why"] = (("Waiting for the first game API read." if self.api.state().get("set")
                                 else "Add your game API key under API to see your account.") if self.api
                                else "No data folder, so the game API is off.")
            if state.get("ok"):
                stamp = state.get("updated_at") or t0
                live = state.get("source") != "api"
                if (live and t0 - last_hist >= 60) or (not live and stamp > last_hist):
                    self.history.append((stamp, dict(state.get("currency") or {}),
                                         {m["name"]: m["quantity"] for m in state.get("materials") or []}))
                    last_hist = stamp
            with self.lock:
                self.data = state
            if state.get("ok") and self.market_enabled:
                self._market_step(state, t0)
            if self.PROGRESS_TAB:
                self._board_step(state, t0)
            if state.get("ok") and self.saved:
                self.saved.maybe_record_skills(state.get("timers") or {})
                total, by = self.worth(state)
                if self.market_has_prices():
                    self.saved.maybe_record_worth(total, by)
        except Exception as exc:  # noqa: BLE001 - shown on the page
            with self.lock:
                self.data = dict(self.data, why=str(exc))
        self._last_hist = last_hist

    def _market_step(self, state, now):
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

    def _board_step(self, state, now):
        """This week's top five and your entry per minigame, from the game API's rankings."""
        if not self.api:
            return
        self.api.want("/public/rankings", 86400)
        keys = minigame_rankings(self.api.get("/public/rankings")[1])
        me = (self.api.user()[1] or {}).get("username")
        for game in MINIGAMES:
            if game not in keys:
                continue
            ep = f"/public/rankings/{keys[game]}"
            self.api.want(ep, RANKINGS_EVERY)
            api_at, body = self.api.get(ep)
            b = ranking_board(body, me)
            if b and (api_at or 0) > (self.leaderboards.get(game) or {}).get("at", 0):
                with self.lock:
                    self.leaderboards[game] = dict(b, at=api_at)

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
               "api": self.api.state() if self.api else None, "live": None,
               "progress_tab": self.PROGRESS_TAB}
        if self.saved:
            out["skills"] = self.saved.skill_view(data.get("timers") or {})
            out["trends"] = self.saved.price_trends()
            out["worth"] = self.saved.worth_view()
        return out
