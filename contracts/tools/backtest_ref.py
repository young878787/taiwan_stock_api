"""回測第二版的參考實作：逐日、逐檔直譯計畫書 2.4 的 B1～B20（docs/plans 的 2026-12-25-backtest-v2），
以及 2026-12-26-backtest-issues 新增的 B23（漲跌停）、B24（收盤判斷的內建出場）、B25（單檔資金權重）。

只用標準庫，不求效能。用途：產生 contracts/fixtures/backtest/ 的黃金樣本，並在測試與真實資料上核對
`kstock.backtest.sim`。正式程式不得 import 本模組（rule: contract-tools-not-imported）。

三個步驟：
- `prepare(market)`：原始列 → 依交易日對齊的價格、復權因子、最後有價日、異常清單（B4、B5、B8、B9、B10）。
- `limit_prices(panel, table)`：每檔每日的漲跌停價；不判定的格子為 None（B23）。`prepare` 已包含。
- `simulate(panel, signals, settings)`：逐日撮合與記帳（B1～B3、B6、B7、B11～B20、B23～B25）。
- `summarise(...)`：計畫書 2.5 的指標。

每個交易日的順序（先後會影響現金，屬於契約）：
1. 次日開盤成交：先賣後買　2. 盤中停損、停利、移動停損　3. 次日收盤成交：先賣後買
4. 收盤訊號　5. 當日收盤（盤後定價）成交：先賣後買　6. 最後有價日強制出場　7. 以收盤計價
"""

from __future__ import annotations

import math
from datetime import date

RELISTED_AFTER = 250  # 連續缺席超過這麼多交易日，前後視為不同的證券
DELISTED_AFTER = 20  # 距資料末端缺席這麼多交易日以上，視為下市
CLOSE_EXITS = ("atr_stop", "breakeven", "profit_lock", "atr_trail", "stale_exit", "time_exit")  # 收盤判斷的內建出場，依判斷順序
BLOCKING = ("stop_loss", "take_profit", "trailing_stop", *CLOSE_EXITS, "max_hold")  # 出場後進場條件要先消失過


# ---------------------------------------------------------------- 價格整理


def _backward_factor(events: list[dict], day: str) -> float:
    factor = 1.0
    for event in sorted(events, key=lambda e: e["ex_date"]):
        if event["ex_date"] <= day:
            factor *= 1.0 / (event["ref_price"] / event["prev_close"])
    return factor


def _in_force(entries: list[dict], day: str) -> dict:
    """生效區間表在某一天適用的那一筆；早於第一筆就用第一筆。"""
    return next((e for e in reversed(entries) if e["effective_from"] <= day), entries[0])


def _listed_rows(rows: list[list]) -> list[list]:
    """B8：第一筆官方行情以前的列（興櫃）不用；完全沒有官方行情的標的原樣保留。"""
    official = [r[0] for r in rows if r[5].startswith(("twse", "tpex"))]
    return [r for r in rows if not official or r[0] >= min(official)]


def _segments(rows: list[list], at: dict[str, int]) -> list[int]:
    """每一列屬於第幾段掛牌期間。"""
    out: list[int] = []
    for i, row in enumerate(rows):
        absent = at[row[0]] - at[rows[i - 1][0]] - 1 if i else 0
        out.append((out[-1] if out else 0) + (absent > RELISTED_AFTER))
    return out


def _jumps(item: dict, rows: list[list], segments: list[int], sessions: list[str], limits: dict) -> list[dict]:
    """B10：普通股復權後仍超過漲跌幅上限的跳動。ETF 不判定（B5）。"""
    if not item["common"] or item["category"] != "stock":
        return []
    found, previous, nth = [], None, 0
    for i, row in enumerate(rows):
        if row[4] is None:
            continue
        adjusted = row[4] * _backward_factor(item["events"], row[0])
        if previous is None:
            previous, nth = (i, adjusted), 1
            continue
        at, before = previous
        change = adjusted / before - 1.0
        relisted = segments[i] != segments[at]
        nth = 0 if relisted else nth
        rate, listed_days = _in_force(limits["entries"], row[0])["limit"], i - at
        fresh = nth < limits["new_listing"]["no_limit_days"] and (segments[i] > 0 or rows[0][0] > sessions[0])
        beyond = (
            change > (1.0 + rate) ** listed_days - 1.0 + limits["tolerance"]
            or change < (1.0 - rate) ** listed_days - 1.0 - limits["tolerance"]
        )
        if relisted or (beyond and not fresh):
            found.append(
                {
                    "symbol": item["symbol"],
                    "date": row[0],
                    "prev_date": rows[at][0],
                    "prev_close": rows[at][4],
                    "close": row[4],
                    "adjusted_return": change,
                    "reason": "relisted" if relisted else "limit",
                }
            )
        previous, nth = (i, adjusted), nth + 1
    return found


def prepare(market: dict) -> dict:
    """`market`：sessions、limits、symbols（symbol、category、common、rows、events）。沒有價格的格子為 None。"""
    sessions = market["sessions"]
    at = {day: i for i, day in enumerate(sessions)}
    panel: dict = {"sessions": sessions, "symbols": [], "categories": [], "common": [], "excluded": {}, "anomalies": []}
    for name in ("open", "high", "low", "close", "factor", "final", "listed"):
        panel[name] = []
    for item in sorted(market["symbols"], key=lambda s: s["symbol"]):
        rows = _listed_rows(item["rows"])
        segments = _segments(rows, at)
        jumps = _jumps(item, rows, segments, sessions, market["limits"])
        columns: dict[str, list] = {name: [None] * len(sessions) for name in ("open", "high", "low", "close")}
        final = [False] * len(sessions)
        for row in rows:
            if row[4] is not None:
                for name, value in zip(columns, row[1:5]):
                    columns[name][at[row[0]]] = value
        for segment in sorted(set(segments)):
            own = [r for r, s in zip(rows, segments) if s == segment]
            priced = [r[0] for r in own if r[4] is not None]
            ended = segment != segments[-1] or len(sessions) - 1 - at[own[-1][0]] >= DELISTED_AFTER
            if priced and ended:
                final[at[priced[-1]]] = True
        factor = []
        for day in sessions:
            value = _backward_factor(item["events"], day)
            for jump in jumps:
                if jump["date"] <= day:
                    value *= 1.0 / (1.0 + jump["adjusted_return"])
            factor.append(value)
        panel["symbols"].append(item["symbol"])
        panel["categories"].append(item["category"])
        panel["common"].append(item["common"] and item["category"] == "stock")
        own_days = {r[0] for r in rows}
        panel["listed"].append([day in own_days for day in sessions])
        for name, values in columns.items():
            panel[name].append(values)
        panel["factor"].append(factor)
        panel["final"].append(final)
        panel["anomalies"] += jumps
        if len(rows) < len(item["rows"]):
            panel["excluded"][item["symbol"]] = len(item["rows"]) - len(rows)
    return {**panel, **limit_prices(panel, market["limits"])}


# ---------------------------------------------------------------- 漲跌停價（B23）


def limit_pair(table: dict, day: str, previous: float, before: float, after: float) -> tuple[float, float]:
    """（漲停價, 跌停價）。基準＝前收；除權息日＝前收 × 前日因子 ÷ 當日因子，取最近的檔位。

    漲停向下、跌停向上取檔位。以「分」的整數計算，避免 100 × 1.1 這類浮點誤差。
    """
    rate = round(_in_force(table["entries"], day)["limit"] * 100)
    steps = _in_force(table["ticks"], day)["steps"]

    def tick(cents: float) -> int:
        return next(round(s["tick"] * 100) for s in steps if s["below"] is None or cents < s["below"] * 100)

    base = round(previous * 100)
    if before != after:
        reference = previous * 100 * before / after
        base = math.floor(reference / tick(reference) + 0.5) * tick(reference)
    up, down = base * (100 + rate), base * (100 - rate)  # 單位為百分之一分
    above, below = tick(up / 100), tick(down / 100)
    return up // (100 * above) * above / 100, -(-down // (100 * below)) * below / 100


def limit_prices(panel: dict, table: dict) -> dict:
    """不判定（None）：非普通股、上市前幾日、前一交易日沒有成交、當天沒有成交、B10 歸零的跳動日。"""
    out: dict = {"limit_up": [], "limit_down": []}
    jumped = {(a["symbol"], a["date"]) for a in panel["anomalies"]}
    for j, symbol in enumerate(panel["symbols"]):
        close, factor = panel["close"][j], panel["factor"][j]
        pairs: list[tuple] = [(None, None)] * len(close)
        last, newly, seen = None, False, 0
        for t, day in enumerate(panel["sessions"]):
            if not panel["listed"][j][t]:
                continue
            if last is None or t - last - 1 > RELISTED_AFTER:  # 一段新的掛牌期間；資料起點就在場的不是新上市
                newly, seen = last is not None or t > 0, 0
            last = t
            if close[t] is None:
                continue
            seen += 1
            fresh = newly and seen <= table["new_listing"]["no_limit_days"]
            if panel["common"][j] and not fresh and t and close[t - 1] is not None and (symbol, day) not in jumped:
                pairs[t] = limit_pair(table, day, close[t - 1], factor[t - 1], factor[t])
        out["limit_up"].append([up for up, _ in pairs])
        out["limit_down"].append([down for _, down in pairs])
    return out


# ---------------------------------------------------------------- 平均真實區間（B24）


def average_true_range(panel: dict, n: int) -> list[list]:
    """每檔每日最近 n 個有價日真實區間的簡單平均，用復權價；前一個收盤也要有，所以第 n＋1 個有價日才有值。"""
    out = []
    for j in range(len(panel["symbols"])):
        ranges: list[float] = []
        column: list = [None] * len(panel["sessions"])
        before = None
        for t in range(len(column)):
            if panel["close"][j][t] is None:
                continue
            high, low, close = (panel[name][j][t] * panel["factor"][j][t] for name in ("high", "low", "close"))
            if before is not None:
                ranges.append(max(high, before) - min(low, before))
            before = close
            if len(ranges) >= n:
                column[t] = math.fsum(ranges[-n:]) / n
        out.append(column)
    return out


# ---------------------------------------------------------------- 撮合與記帳


class _Book:
    def __init__(self, panel: dict, settings: dict, weight: list | None) -> None:
        self.p, self.s = panel, settings
        self.weight = weight  # [標的][交易日] 的倍數；None＝平均分配
        self.cash = float(settings["capital_twd"])
        self.held: list[dict] = []  # 依買進順序
        self.waiting: list[tuple[int, int]] = []  # 停牌中的買單（標的, 訊號日），保留名額
        self.queue: list[tuple[int, int]] = []  # 最近一次訊號的買單，依排名
        self.blocked: set[int] = set()
        self.trades: list[dict] = []
        self.unfilled: list[dict] = []
        self.last_fail: dict[int, int] = {}
        self.signals_seen = 0
        self.atr = {name: average_true_range(panel, settings[f"{name}_days"]) for name in ("atr_stop", "atr_trail") if settings[name] is not None}

    def rates(self, j: int, t: int) -> tuple[float, float]:
        """（手續費率, 證交稅率），依類別與成交日（B16）。"""
        day, category = self.p["sessions"][t], self.p["categories"][j]
        for e in self.s["costs"]:
            if e["category"] == category and e["effective_from"] <= day and (e["effective_to"] or "9999") >= day:
                return e["commission_rate"] * self.s["commission_discount"], e["sell_tax_rate"]
        raise ValueError(f"成本表沒有 {category} {day}")

    def locked(self, side: str, j: int, t: int, raw: float) -> bool:
        """成交價到了漲停（買）或跌停（賣），視為成交不了（B23）；沒有開啟或不判定時一律成交。"""
        limit = self.p[f"limit_{side}"][j][t] if self.s["price_limits"] else None
        return limit is not None and (raw >= limit if side == "up" else raw <= limit)

    def missed(self, j: int, t: int, reason: str) -> None:
        """記一次沒買成；同一檔連續沒買成只記第一次。"""
        if self.last_fail.get(j, -9) < self.signals_seen - 1:
            self.unfilled.append({"date": self.p["sessions"][t], "symbol": self.p["symbols"][j], "reason": reason})
        self.last_fail[j] = self.signals_seen

    def shares_at(self, trade: dict, t: int) -> float:
        """股利再投入、分割與減資後的等效股數（B9）。"""
        factor = self.p["factor"][trade["j"]]
        return trade["entry_shares"] * (factor[t] / factor[trade["entry_t"]])

    def value(self, trade: dict, t: int, prices: list | None) -> float:
        """持股市值；當天沒有價格就用最後收盤（B6）。"""
        price = prices[trade["j"]][t] if prices is not None else None
        if price is not None:
            return self.shares_at(trade, t) * price
        return self.shares_at(trade, trade["last_t"]) * trade["last_close"]

    # ── 買 ──

    def _size(self, budget: float, price: float, rate: float) -> int:
        """含手續費不超過預算的最大股數，取整到交易單位（B15、B16）。"""
        lot, minimum = self.s["lot"], self.s["min_commission_twd"]
        most = min(budget / (price * (1.0 + rate)), (budget - minimum) / price)
        shares = math.floor(most / lot) * lot
        while shares > 0 and shares * price + max(minimum, shares * price * rate) > budget:
            shares -= lot
        return max(shares, 0)

    def buy(self, j: int, signal_t: int, t: int, raw: float, equity: float) -> None:
        if self.locked("up", j, t, raw):  # 不保留名額；條件還成立，下一次訊號會重新排隊
            self.missed(j, t, "limit_up")
            return
        price = raw * (1.0 + self.s["slippage"])
        rate, _ = self.rates(j, t)
        target = equity / self.s["max_positions"]
        if self.weight is not None:  # B25：取訊號日的倍數
            target *= self.weight[j][signal_t]
        target = min(target, equity * self.s["max_weight"])
        shares = self._size(min(target, self.cash), price, rate)
        if shares < self.s["lot"]:
            affordable = self._size(target, price, rate) >= self.s["lot"]
            self.missed(j, t, "insufficient_cash" if affordable else "below_one_lot")
            return
        amount = shares * price
        cost = max(self.s["min_commission_twd"], amount * rate)
        self.cash -= amount + cost
        trade = {
            "j": j,
            "signal_t": signal_t,
            "entry_t": t,
            "entry_price": price,
            "entry_shares": shares,
            "entry_amount": amount,
            "entry_cost": cost,
            "entry_slippage": shares * raw * self.s["slippage"],
            "exit_t": None,
            "exit_reason": None,
            "pending": None,
            "stuck_t": None,  # 盤中觸發卻鎖在跌停的那一天；當天不再嘗試
            "delayed": 0,  # 因跌停而沒賣掉的次數
            "peak": price * self.p["factor"][j][t],
            "last_t": t,
            "last_close": self.p["close"][j][t],
        }
        self.held.append(trade)
        self.trades.append(trade)

    # ── 賣 ──

    def sale(self, trade: dict, t: int, raw: float) -> tuple[float, float, float, float, float]:
        """這時賣掉的（成交價, 股數, 金額, 手續費, 證交稅）。"""
        price = raw * (1.0 - self.s["slippage"])
        shares = self.shares_at(trade, t)
        rate, tax_rate = self.rates(trade["j"], t)
        amount = shares * price
        return price, shares, amount, max(self.s["min_commission_twd"], amount * rate), amount * tax_rate

    def sell(self, trade: dict, t: int, raw: float, reason: str) -> None:
        price, shares, amount, commission, tax = self.sale(trade, t, raw)
        self.cash += amount - commission - tax
        trade.update(
            exit_t=t,
            exit_price=price,
            exit_shares=shares,
            exit_amount=amount,
            exit_commission=commission,
            exit_tax=tax,
            exit_slippage=shares * raw * self.s["slippage"],
            exit_reason=reason,
        )
        self.held.remove(trade)
        if reason in BLOCKING and self.s["reentry"] == "after_reset":
            self.blocked.add(trade["j"])

    # ── 每日步驟 ──

    def execute(self, t: int, prices: list) -> None:
        for trade in list(self.held):  # 先賣後買（B14）；沒有價格就等下一個有價日（B3）
            raw = prices[trade["j"]][t]
            if not trade["pending"] or raw is None or trade["stuck_t"] == t:
                continue
            if self.locked("down", trade["j"], t, raw):  # 賣不掉就順延，出場原因不變
                trade["delayed"] += 1
            else:
                self.sell(trade, t, raw, trade["pending"])
        equity = self.cash
        for trade in self.held:
            equity += self.value(trade, t, prices)
        orders, self.waiting, self.queue = [*self.waiting, *self.queue], [], []
        for j, signal_t in orders:
            if len(self.held) + len(self.waiting) >= self.s["max_positions"]:
                break
            if prices[j][t] is None:
                # 訊號日就是最後有價日，而且缺席已久：確定等不到，取消
                if not (self.p["final"][j][signal_t] and t - signal_t >= DELISTED_AFTER):
                    self.waiting.append((j, signal_t))
            else:
                self.buy(j, signal_t, t, prices[j][t], equity)

    def intraday(self, t: int) -> None:
        """B11、B12：用當日開高低判斷；停損先於停利，跳空以開盤價成交。"""
        stop, take, trail = self.s["stop_loss"], self.s["take_profit"], self.s["trailing_stop"]
        for trade in list(self.held):
            j = trade["j"]
            if self.p["close"][j][t] is None:
                continue
            factor = self.p["factor"][j][t]
            entry = trade["entry_price"] * self.p["factor"][j][trade["entry_t"]]
            opened, high, low = (self.p[name][j][t] for name in ("open", "high", "low"))
            floor, reason = -math.inf, None
            if stop is not None:
                floor, reason = entry * (1.0 - stop) / factor, "stop_loss"
            if trail is not None and trade["peak"] * (1.0 - trail) / factor > floor:
                floor, reason = trade["peak"] * (1.0 - trail) / factor, "trailing_stop"
            ceiling = entry * (1.0 + take) / factor if take is not None else math.inf
            if opened <= floor:
                raw = opened
            elif opened >= ceiling:
                raw, reason = opened, "take_profit"
            elif low <= floor:
                raw = floor
            elif high >= ceiling:
                raw, reason = ceiling, "take_profit"
            else:
                trade["peak"] = max(trade["peak"], high * factor)
                continue
            if not self.locked("down", j, t, raw):
                self.sell(trade, t, raw, reason)
            elif not trade["pending"]:  # 觸發了卻鎖在跌停：轉成待賣；原本就在待賣的維持原因與成交時點
                trade.update(pending=reason, stuck_t=t, delayed=trade["delayed"] + 1)

    def judge(self, trade: dict, t: int) -> str | None:
        """B24：收盤判斷的內建出場。成本是含滑價的買價，最高價含當日高點，都以復權價比較；天數含停牌日。"""
        s, j = self.s, trade["j"]
        raw, factor = self.p["close"][j][t], self.p["factor"][j]
        if raw is None:
            return None
        price, cost = raw * factor[t], trade["entry_price"] * factor[trade["entry_t"]]
        best, held = trade["peak"] / cost - 1.0, t - trade["entry_t"]
        _, _, amount, commission, tax = self.sale(trade, t, raw)
        received, paid = amount - commission - tax, trade["entry_amount"] + trade["entry_cost"]  # 相等就是保本線
        if s["atr_stop"] is not None:
            risk = self.atr["atr_stop"][j][trade["signal_t"]]
            if risk is not None and price <= cost - s["atr_stop"] * risk:
                return "atr_stop"
        if s["breakeven"] is not None and best >= s["breakeven"] and received <= paid:
            return "breakeven"
        if s["profit_lock"] is not None and best >= s["profit_lock"] and price <= trade["peak"] * (1.0 - s["profit_lock_trail"]):
            return "profit_lock"
        if s["atr_trail"] is not None:
            risk = self.atr["atr_trail"][j][t]
            if risk is not None and price <= trade["peak"] - s["atr_trail"] * risk:
                return "atr_trail"
        if s["stale_exit"] is not None and held >= s["stale_exit"] and best < s["stale_exit_gain"] and received >= paid:
            return "stale_exit"
        if s["time_exit"] is not None and held >= s["time_exit"] and price < cost * (1.0 + s["time_exit_gain"]):
            return "time_exit"
        return None

    def delist(self, t: int) -> None:
        """B7：最後有價日以收盤價強制出場。"""
        for trade in list(self.held):
            if self.p["final"][trade["j"]][t]:
                self.sell(trade, t, self.p["close"][trade["j"]][t], "delisted")

    def signal(self, t: int, signals: dict) -> None:
        close = self.p["close"]
        if signals["signal_day"][t]:
            self.signals_seen += 1
            pool = [
                (-signals["score"][j][t], j)
                for j in range(len(close))
                if signals["pool"][j][t] and close[j][t] is not None and signals["score"][j][t] is not None
            ]
            ranks = {j: i + 1 for i, (_, j) in enumerate(sorted(pool))}  # 同分依代碼（B13）
            for trade in self.held:
                if trade["pending"] or close[trade["j"]][t] is None:
                    continue
                if signals["exit"][trade["j"]][t]:
                    trade["pending"] = "signal"
                elif self.s["rank_out"] is not None and ranks.get(trade["j"], math.inf) > self.s["rank_out"]:
                    trade["pending"] = "rank_out"
            busy = {trade["j"] for trade in self.held} | {j for j, _ in self.waiting}
            for j in range(len(close)):
                if close[j][t] is not None and not signals["entry"][j][t]:
                    self.blocked.discard(j)
            self.queue = [
                (j, t)
                for _, j in sorted(pool)
                if signals["entry"][j][t]
                and signals["allow"][j][t]
                and j not in busy
                and j not in self.blocked
                and (self.weight is None or (self.weight[j][t] is not None and self.weight[j][t] > 0))
            ]
        for trade in self.held:  # 每個交易日收盤都判斷，不限訊號日
            if not trade["pending"]:
                trade["pending"] = self.judge(trade, t)
        if self.s["max_hold"] is not None:
            for trade in self.held:
                if not trade["pending"] and t - trade["entry_t"] >= self.s["max_hold"]:
                    trade["pending"] = "max_hold"


def simulate(panel: dict, signals: dict, settings: dict) -> dict:
    """`signals` 的每個矩陣都是 [標的][交易日]；`settings` 欄位見 `_Book` 的用法。"""
    book, days = _Book(panel, settings, signals.get("weight")), len(panel["sessions"])
    equity, cash, largest = [], [], []
    for t in range(days):
        if settings["execution"] == "next_open":
            book.execute(t, panel["open"])
        book.intraday(t)
        if settings["execution"] == "next_close":
            book.execute(t, panel["close"])
        book.signal(t, signals)
        if settings["execution"] == "same_close":
            book.execute(t, panel["close"])
        book.delist(t)
        total, most = book.cash, 0.0
        for trade in book.held:
            if panel["close"][trade["j"]][t] is not None:
                trade["last_t"], trade["last_close"] = t, panel["close"][trade["j"]][t]
            total += book.value(trade, t, None)
            most = max(most, book.value(trade, t, None))
        equity.append(total)
        cash.append(book.cash)
        largest.append(most)
    return {
        "equity": equity,
        "cash": cash,
        "largest": largest,  # 每日市值最大的一檔
        "trades": [_trade_row(panel, trade, book, days - 1) for trade in book.trades],
        "unfilled": book.unfilled,
    }


def _trade_row(panel: dict, trade: dict, book: _Book, last: int) -> dict:
    sessions, closed = panel["sessions"], trade["exit_t"] is not None
    paid = trade["entry_amount"] + trade["entry_cost"]
    row = {
        "symbol": panel["symbols"][trade["j"]],
        "status": "closed" if closed else "open",
        "signal_date": sessions[trade["signal_t"]],
        "entry_date": sessions[trade["entry_t"]],
        "entry_price": trade["entry_price"],
        "entry_shares": trade["entry_shares"],
        "entry_amount": trade["entry_amount"],
        "entry_cost": trade["entry_cost"],
        "exit_date": sessions[trade["exit_t"]] if closed else None,
        "exit_price": trade.get("exit_price"),
        "exit_shares": trade.get("exit_shares"),
        "exit_amount": trade.get("exit_amount"),
        "exit_cost": trade["exit_commission"] + trade["exit_tax"] if closed else None,
        "exit_reason": trade["exit_reason"],
        "last_price": trade["exit_price"] if closed else trade["last_close"],
        "holding_days": (trade["exit_t"] if closed else last) - trade["entry_t"],
        "delayed": trade["delayed"],
    }
    if closed:
        profit = trade["exit_amount"] - row["exit_cost"] - paid
    else:
        profit = book.value(trade, last, None) - paid
    return {**row, "net_profit_twd": profit, "net_return": profit / paid}


# ---------------------------------------------------------------- 指標（計畫書 2.5）


def curve_metrics(sessions: list[str], equity: list[float], base: float) -> dict:
    """日報酬自第二個交易日起算；第一天收盤前的成本併入第一筆日報酬。"""
    total = equity[-1] / base - 1.0
    days = (date.fromisoformat(sessions[-1]) - date.fromisoformat(sessions[0])).days
    annual = (1.0 + total) ** (365.25 / days) - 1.0 if days else 0.0
    before = [base, *equity[1:-1]]
    returns = [now / then - 1.0 for now, then in zip(equity[1:], before)]
    mean = math.fsum(returns) / len(returns)
    std = math.sqrt(math.fsum((r - mean) ** 2 for r in returns) / (len(returns) - 1)) if len(returns) > 1 else 0.0
    downside = math.sqrt(math.fsum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    peak, peak_day, worst, longest = base, sessions[0], 0.0, 0
    for day, value in zip(sessions, equity):
        if value >= peak:
            peak, peak_day = value, day
        else:
            worst = max(worst, 1.0 - value / peak)
            longest = max(longest, (date.fromisoformat(day) - date.fromisoformat(peak_day)).days)
    return {
        "total_return": total,
        "annual_return": annual,
        "sharpe": mean / std * math.sqrt(252) if std > 0 else None,
        "sortino": mean / downside * math.sqrt(252) if downside > 0 else None,
        "volatility": std * math.sqrt(252),
        "max_drawdown": worst,
        "longest_drawdown_days": longest,
        "calmar": annual / worst if worst > 0 else None,
    }


def order_stats(trades: list[dict], unfilled: list[dict]) -> dict:
    closed = [t for t in trades if t["status"] == "closed"]
    wins = [t["net_profit_twd"] for t in closed if t["net_profit_twd"] > 0]
    losses = [t["net_profit_twd"] for t in closed if t["net_profit_twd"] <= 0]
    count = len(closed)
    return {
        "closed_trades": count,
        "open_positions": len(trades) - count,
        "buy_orders": len(trades),
        "sell_orders": count,
        "unfilled_cash": sum(u["reason"] == "insufficient_cash" for u in unfilled),
        "unfilled_lot": sum(u["reason"] == "below_one_lot" for u in unfilled),
        "unfilled_limit_up": sum(u["reason"] == "limit_up" for u in unfilled),
        "delayed_limit_down": sum(t["delayed"] > 0 for t in trades),
        "win_rate": len(wins) / count if count else None,
        "profit_factor": math.fsum(wins) / -math.fsum(losses) if losses and math.fsum(losses) < 0 else None,
        "avg_win_twd": math.fsum(wins) / len(wins) if wins else None,
        "avg_loss_twd": math.fsum(losses) / len(losses) if losses else None,
        "avg_return": math.fsum(t["net_return"] for t in closed) / count if count else None,
        "avg_holding_days": sum(t["holding_days"] for t in closed) / count if count else None,
    }


def periods(sessions: list[str], equity: list[float], base: float, width: int) -> list[dict]:
    """逐年（width=4）或逐月（width=7）：報酬以前一期期末權益為底；MDD 只看期內。"""
    rows: list[dict] = []
    opening = base
    for key in sorted({day[:width] for day in sessions}):
        own = [value for day, value in zip(sessions, equity) if day[:width] == key]
        peak, worst = opening, 0.0
        for value in own:
            peak = max(peak, value)
            worst = max(worst, 1.0 - value / peak)
        rows.append({"period": key, "net_profit_twd": own[-1] - opening, "net_return": own[-1] / opening - 1.0, "max_drawdown": worst})
        opening = own[-1]
    return rows


def summarise(panel: dict, outcome: dict, capital: float) -> dict:
    sessions, equity = panel["sessions"], outcome["equity"]
    return {
        "metrics": curve_metrics(sessions, equity, capital),
        "orders": order_stats(outcome["trades"], outcome["unfilled"]),
        "yearly": periods(sessions, equity, capital, 4),
        "monthly": periods(sessions, equity, capital, 7),
    }
