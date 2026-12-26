"""編譯後的撮合與記帳核心：一次跑完一組參數，單執行緒、逐位元可重現。

規則是計畫書 2.4 的 B1～B20 與後來新增的 B23（漲跌停）、B24（收盤判斷的內建出場）、B25（單檔資金權重），每日順序與算式必須和參考實作 `contracts/tools/backtest_ref.py` 相同
（黃金樣本與隨機市場的測試比對兩者）。改規則時先改參考實作。

- 訊號與 `priced`（當天有沒有價格）是 [交易日, 標的]，價格是 [標的, 交易日]；全部為 C 順序，
  只有一檔時型別也不變，不會多編譯一次。
- 釋放 GIL：最佳化用多條執行緒各跑一組參數，彼此不共用可寫的陣列。
- 不開 fastmath：會改變浮點運算順序，結果就不再相同。
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

NEXT_OPEN, NEXT_CLOSE, SAME_CLOSE = 0, 1, 2

# 出場原因的代碼；順序就是 REASONS 的索引
REASONS = (
    "signal", "stop_loss", "take_profit", "trailing_stop", "max_hold", "rank_out", "delisted",
    "atr_stop", "breakeven", "profit_lock", "atr_trail", "stale_exit", "time_exit",
)
SIGNAL, STOP, TAKE, TRAIL, MAX_HOLD, RANK_OUT, DELISTED, ATR_STOP, BREAKEVEN, LOCK, ATR_TRAIL, STALE, TIME = range(len(REASONS))
NONE = -1

# 沒買成的原因代碼；順序就是 UNFILLED 的索引
UNFILLED = ("insufficient_cash", "below_one_lot", "limit_up")
NO_CASH, NO_LOT, LIMIT_UP = range(3)

DELISTED_AFTER = 20

TRADE_DTYPE = np.dtype(
    [
        ("col", np.int32),
        ("signal_row", np.int32),
        ("entry_row", np.int32),
        ("exit_row", np.int32),  # −1＝期末仍持有
        ("reason", np.int32),
        ("entry_price", np.float64),
        ("entry_shares", np.float64),
        ("entry_amount", np.float64),
        ("entry_cost", np.float64),
        ("entry_slippage", np.float64),
        ("exit_price", np.float64),
        ("exit_shares", np.float64),
        ("exit_amount", np.float64),
        ("exit_commission", np.float64),
        ("exit_tax", np.float64),
        ("exit_slippage", np.float64),
        ("last_price", np.float64),
        ("profit", np.float64),
        ("delayed", np.int32),  # 因跌停而沒賣掉的次數
    ]
)
UNFILLED_DTYPE = np.dtype([("row", np.int32), ("col", np.int32), ("reason", np.int32)])

# 設定以一條浮點陣列傳入；沒有設定的項目為 NaN
_KEYS = (
    "capital", "max_positions", "reset", "lot", "slippage", "minimum", "stop", "take", "trail", "max_hold", "rank_out",
    "atr_stop", "breakeven", "lock", "lock_trail", "atr_trail", "stale", "stale_gain", "time", "time_gain", "max_weight",
)
(
    P_CAPITAL, P_SLOTS, P_RESET, P_LOT, P_SLIP, P_MIN, P_STOP, P_TAKE, P_TRAIL, P_HOLD, P_RANK,
    P_ATR_STOP, P_BREAKEVEN, P_LOCK, P_LOCK_TRAIL, P_ATR_TRAIL, P_STALE, P_STALE_GAIN, P_TIME, P_TIME_GAIN, P_MAX_WEIGHT,
) = range(len(_KEYS))
_JUDGED = np.array([P_ATR_STOP, P_BREAKEVEN, P_LOCK, P_ATR_TRAIL, P_STALE, P_TIME])  # 收盤判斷的內建出場


def pack(**values: float | None) -> np.ndarray:
    """設定 → 核心用的陣列；鍵必須剛好是 `_KEYS`。"""
    if set(values) != set(_KEYS):
        raise ValueError(f"設定的鍵不符：{sorted(set(values) ^ set(_KEYS))}")
    return np.array([math.nan if values[key] is None else float(values[key]) for key in _KEYS])


@njit(nogil=True, cache=True)
def _size(budget, price, rate, lot, minimum):
    """含手續費不超過預算的最大股數，取整到交易單位。"""
    most = min(budget / (price * (1.0 + rate)), (budget - minimum) / price)
    shares = math.floor(most / lot) * lot
    while shares > 0 and shares * price + max(minimum, shares * price * rate) > budget:
        shares -= lot
    return max(shares, 0.0)


@njit(nogil=True, cache=True)
def _grown(array, dtype_like):
    bigger = np.zeros(array.size * 2, dtype_like.dtype)
    bigger[: array.size] = array
    return bigger


@njit(nogil=True, cache=True)
def _blocks(reason):
    """這種出場之後，進場條件要先消失過才能再買（同一份清單見 `blocks.check.BLOCKING_EXITS`）。"""
    return reason not in (SIGNAL, RANK_OUT, DELISTED)


@njit(nogil=True, cache=True)
def _outside(j, limit, score, pool, priced):
    """第 `j` 檔是否不在前 `limit` 名；不在排名範圍內（沒資格、沒分數）一律算跌出。"""
    if not pool[j] or math.isnan(score[j]):
        return True
    mine = score[j]
    better = 0
    for i in range(score.size):  # 不用分支，編譯器才能一次比較多檔；沒有分數的比較結果為 False
        ahead = (score[i] > mine) | ((score[i] == mine) & (i < j))
        better += ahead & (pool[i] != 0) & priced[i]
    return better >= limit


@njit(nogil=True, cache=True)
def simulate(
    first, last, mode,
    opened, high, low, close, factor, final, priced,
    commission, tax, category,
    signal_day, state, allow, leave, pool, score, weight,
    limit_up, limit_down, atr_stop, atr_trail,
    p,
):
    """模擬 [first, last] 列。回傳（權益, 現金, 持股市值, 最大一檔的市值, 交易, 沒買成）。

    `commission`、`tax`：[交易日, 類別]，已乘折數。`state` 進場條件是否成立、`allow` 宇宙與過濾、
    `leave` 反向訊號、`pool` 排名範圍、`score` 排名分數（0 列＝沒有排名，依欄號）、
    `weight` 每檔金額的倍數，取訊號日的值（0 列＝平均分配）。
    `limit_up`、`limit_down`：[標的, 交易日] 的漲跌停價，不判定為 NaN；0 列＝不模擬漲跌停。
    `atr_stop`、`atr_trail`：[標的, 交易日] 的平均真實區間（復權價），沒有設定該出場時為 0 列。
    """
    days, count = last - first + 1, close.shape[0]
    slots, lot, slip, minimum = int(p[P_SLOTS]), p[P_LOT], p[P_SLIP], p[P_MIN]
    use_stop, use_take = not math.isnan(p[P_STOP]), not math.isnan(p[P_TAKE])
    use_trail, use_hold, use_rank = not math.isnan(p[P_TRAIL]), not math.isnan(p[P_HOLD]), not math.isnan(p[P_RANK])
    judged = not np.isnan(p[_JUDGED]).all()
    intraday = use_stop or use_take or use_trail or judged  # 收盤判斷的出場也要逐日更新最高價
    scored, weighted, limited = score.shape[0] > 0, weight.shape[0] > 0, limit_up.shape[0] > 0

    equity, cash_curve, held_value, largest = np.empty(days), np.empty(days), np.empty(days), np.empty(days)
    trades = np.zeros(256, TRADE_DTYPE)
    unfilled = np.zeros(64, UNFILLED_DTYPE)
    trade_count = unfilled_count = 0

    # 持倉依買進順序；`held` 存交易編號，其餘以交易編號以外的平行陣列記錄
    held = np.empty(slots, np.int64)
    peak, pending = np.empty(slots), np.empty(slots, np.int64)
    last_row, last_close = np.empty(slots, np.int64), np.empty(slots)
    stuck = np.full(count, -1, np.int64)  # 盤中觸發卻鎖在跌停的那一天；當天不再嘗試
    n_held = 0
    orders, order_row = np.empty(count + slots, np.int64), np.empty(count + slots, np.int64)
    n_wait = n_queue = 0  # orders 前段是停牌中保留的買單，後段是最近一次訊號
    busy, blocked = np.zeros(count, np.bool_), np.zeros(count, np.bool_)  # busy＝持有或保留中
    last_fail = np.full(count, -9, np.int64)
    seen = 0
    no_score = np.zeros(count, np.float64)
    cash = p[P_CAPITAL]

    for t in range(first, last + 1):
        for step in range(3):  # 0 開盤、1 收盤、2 當日收盤（訊號之後）
            if step == 1 and intraday:
                # 盤中停損、停利、移動停損（先於收盤成交）
                i = 0
                while i < n_held:
                    k = held[i]
                    j = trades[k]["col"]
                    if math.isnan(close[j, t]):
                        i += 1
                        continue
                    f = factor[j, t]
                    base = trades[k]["entry_price"] * factor[j, trades[k]["entry_row"]]
                    floor, reason = -math.inf, NONE
                    if use_stop:
                        floor, reason = base * (1.0 - p[P_STOP]) / f, STOP
                    if use_trail and peak[i] * (1.0 - p[P_TRAIL]) / f > floor:
                        floor, reason = peak[i] * (1.0 - p[P_TRAIL]) / f, TRAIL
                    ceiling = base * (1.0 + p[P_TAKE]) / f if use_take else math.inf
                    if opened[j, t] <= floor:
                        raw = opened[j, t]
                    elif opened[j, t] >= ceiling:
                        raw, reason = opened[j, t], TAKE
                    elif low[j, t] <= floor:
                        raw = floor
                    elif high[j, t] >= ceiling:
                        raw, reason = ceiling, TAKE
                    else:
                        peak[i] = max(peak[i], high[j, t] * f)
                        i += 1
                        continue
                    if limited and raw <= limit_down[j, t]:  # 鎖在跌停：轉成待賣；原本就在待賣的維持原因與成交時點
                        if pending[i] == NONE:
                            pending[i], stuck[j] = reason, t
                            trades[k]["delayed"] += 1
                        i += 1
                        continue
                    cash += _close(trades, k, t, raw, reason, factor, slip, minimum, commission, tax, category)
                    busy[j] = False
                    blocked[j] = blocked[j] or p[P_RESET] > 0
                    n_held = _drop(i, n_held, held, peak, pending, last_row, last_close)

            if step == 2:
                # ── 收盤訊號 ──
                if signal_day[t]:
                    seen += 1
                    row_score = score[t] if scored else no_score
                    for i in range(n_held):
                        j = trades[held[i]]["col"]
                        if pending[i] != NONE or math.isnan(close[j, t]):
                            continue
                        if leave[t, j]:
                            pending[i] = SIGNAL
                        elif use_rank and _outside(j, p[P_RANK], row_score, pool[t], priced[t]):
                            pending[i] = RANK_OUT
                    n_queue = 0
                    for j in range(count):
                        if not priced[t, j]:
                            continue
                        if not state[t, j]:
                            blocked[j] = False
                        elif weighted and not weight[t, j] > 0.0:  # 沒有倍數（NaN）也不買
                            continue
                        elif allow[t, j] and pool[t, j] and not busy[j] and not blocked[j] and not math.isnan(row_score[j]):
                            orders[n_wait + n_queue], order_row[n_wait + n_queue] = j, t
                            n_queue += 1
                if judged:
                    for i in range(n_held):
                        if pending[i] == NONE and not math.isnan(close[trades[held[i]]["col"], t]):
                            pending[i] = _judge(trades, held[i], t, peak[i], close, factor, slip, minimum, commission, tax, category, atr_stop, atr_trail, p)
                if use_hold:
                    for i in range(n_held):
                        if pending[i] == NONE and t - trades[held[i]]["entry_row"] >= p[P_HOLD]:
                            pending[i] = MAX_HOLD

            if step != mode:
                continue

            # ── 成交：先賣後買 ──
            prices = opened if step == 0 else close
            i = 0
            while i < n_held:
                k = held[i]
                j = trades[k]["col"]
                if pending[i] == NONE or math.isnan(prices[j, t]) or stuck[j] == t:
                    i += 1
                    continue
                if limited and prices[j, t] <= limit_down[j, t]:  # 賣不掉就順延，出場原因不變
                    trades[k]["delayed"] += 1
                    i += 1
                    continue
                reason = pending[i]
                cash += _close(trades, k, t, prices[j, t], reason, factor, slip, minimum, commission, tax, category)
                busy[j] = False
                if _blocks(reason) and p[P_RESET] > 0:
                    blocked[j] = True
                n_held = _drop(i, n_held, held, peak, pending, last_row, last_close)
            total = n_wait + n_queue
            if not total:
                continue
            if scored and n_queue > 1 and n_held < slots:  # 有名額才需要排序；同分依欄號，所以用穩定排序
                fresh = orders[n_wait:total]
                keys = np.empty(n_queue)
                for i in range(n_queue):
                    keys[i] = -score[order_row[n_wait], fresh[i]]
                fresh[:] = fresh[np.argsort(keys, kind="mergesort")]
            worth = cash
            for i in range(n_held):
                k = held[i]
                j, entered = trades[k]["col"], trades[k]["entry_row"]
                if math.isnan(prices[j, t]):
                    worth += trades[k]["entry_shares"] * (factor[j, last_row[i]] / factor[j, entered]) * last_close[i]
                else:
                    worth += trades[k]["entry_shares"] * (factor[j, t] / factor[j, entered]) * prices[j, t]
            share, most = worth / slots, worth * p[P_MAX_WEIGHT]
            kept = 0
            for i in range(total):
                j, signal_row = orders[i], order_row[i]
                if i < n_wait:
                    busy[j] = False
                if n_held + kept >= slots:
                    continue
                if math.isnan(prices[j, t]):
                    # 訊號日就是最後有價日，而且缺席已久：確定等不到，取消
                    if not (final[j, signal_row] and t - signal_row >= DELISTED_AFTER):
                        orders[kept], order_row[kept] = j, signal_row
                        busy[j] = True
                        kept += 1
                    continue
                price, rate = prices[j, t] * (1.0 + slip), commission[t, category[j]]
                target = min(share * weight[signal_row, j] if weighted else share, most)
                locked = limited and prices[j, t] >= limit_up[j, t]  # 漲停買不到，不保留名額
                shares = 0.0 if locked else _size(min(target, cash), price, rate, lot, minimum)
                if shares < lot:
                    if last_fail[j] < seen - 1:  # 連續沒買成只記一次
                        if unfilled_count == unfilled.size:
                            unfilled = _grown(unfilled, unfilled)
                        unfilled[unfilled_count]["row"] = t
                        unfilled[unfilled_count]["col"] = j
                        affordable = _size(target, price, rate, lot, minimum) >= lot
                        unfilled[unfilled_count]["reason"] = LIMIT_UP if locked else NO_CASH if affordable else NO_LOT
                        unfilled_count += 1
                    last_fail[j] = seen
                    continue
                amount = shares * price
                cost = max(minimum, amount * rate)
                cash -= amount + cost
                if trade_count == trades.size:
                    trades = _grown(trades, trades)
                new = trades[trade_count]
                new["col"], new["signal_row"], new["entry_row"], new["exit_row"], new["reason"] = j, signal_row, t, -1, NONE
                new["entry_price"], new["entry_shares"], new["entry_amount"] = price, shares, amount
                new["entry_cost"], new["entry_slippage"] = cost, shares * prices[j, t] * slip
                held[n_held], peak[n_held], pending[n_held] = trade_count, price * factor[j, t], NONE
                last_row[n_held], last_close[n_held] = t, close[j, t]
                busy[j] = True
                n_held += 1
                trade_count += 1
            n_wait, n_queue = kept, 0

        # ── 下市：最後有價日以收盤價強制出場 ──
        i = 0
        while i < n_held:
            j = trades[held[i]]["col"]
            if final[j, t]:
                cash += _close(trades, held[i], t, close[j, t], DELISTED, factor, slip, minimum, commission, tax, category)
                busy[j] = False
                n_held = _drop(i, n_held, held, peak, pending, last_row, last_close)
            else:
                i += 1

        # ── 以收盤計價 ──
        holding, total_value, biggest = 0.0, cash, 0.0
        for i in range(n_held):
            k = held[i]
            j = trades[k]["col"]
            if not math.isnan(close[j, t]):
                last_row[i], last_close[i] = t, close[j, t]
            value = trades[k]["entry_shares"] * (factor[j, last_row[i]] / factor[j, trades[k]["entry_row"]]) * last_close[i]
            holding += value
            total_value += value
            biggest = max(biggest, value)
        equity[t - first], cash_curve[t - first], held_value[t - first], largest[t - first] = total_value, cash, holding, biggest

    for i in range(n_held):  # 期末持倉：以最後收盤計價，不計出場成本
        k = held[i]
        j = trades[k]["col"]
        value = trades[k]["entry_shares"] * (factor[j, last_row[i]] / factor[j, trades[k]["entry_row"]]) * last_close[i]
        trades[k]["last_price"] = last_close[i]
        trades[k]["profit"] = value - (trades[k]["entry_amount"] + trades[k]["entry_cost"])
    return equity, cash_curve, held_value, largest, trades[:trade_count].copy(), unfilled[:unfilled_count].copy()


@njit(nogil=True, cache=True)
def _sale(trades, k, t, raw, factor, slip, minimum, commission, tax, category):
    """這時賣掉的（成交價, 股數, 金額, 手續費, 證交稅）。"""
    j, entered = trades[k]["col"], trades[k]["entry_row"]
    price = raw * (1.0 - slip)
    shares = trades[k]["entry_shares"] * (factor[j, t] / factor[j, entered])
    amount = shares * price
    return price, shares, amount, max(minimum, amount * commission[t, category[j]]), amount * tax[t, category[j]]


@njit(nogil=True, cache=True)
def _judge(trades, k, t, peak, close, factor, slip, minimum, commission, tax, category, atr_stop, atr_trail, p):
    """收盤判斷的內建出場：回傳第一個成立的原因。沒有設定的為 NaN，比較結果都是不成立。"""
    j, entered = trades[k]["col"], trades[k]["entry_row"]
    price, cost = close[j, t] * factor[j, t], trades[k]["entry_price"] * factor[j, entered]
    best, days = peak / cost - 1.0, t - entered
    _, _, amount, fee, duty = _sale(trades, k, t, close[j, t], factor, slip, minimum, commission, tax, category)
    received, paid = amount - fee - duty, trades[k]["entry_amount"] + trades[k]["entry_cost"]  # 相等就是保本線
    if atr_stop.shape[0] and price <= cost - p[P_ATR_STOP] * atr_stop[j, trades[k]["signal_row"]]:
        return ATR_STOP
    if best >= p[P_BREAKEVEN] and received <= paid:
        return BREAKEVEN
    if best >= p[P_LOCK] and price <= peak * (1.0 - p[P_LOCK_TRAIL]):
        return LOCK
    if atr_trail.shape[0] and price <= peak - p[P_ATR_TRAIL] * atr_trail[j, t]:
        return ATR_TRAIL
    if days >= p[P_STALE] and best < p[P_STALE_GAIN] and received >= paid:
        return STALE
    if days >= p[P_TIME] and price < cost * (1.0 + p[P_TIME_GAIN]):
        return TIME
    return NONE


@njit(nogil=True, cache=True)
def _close(trades, k, t, raw, reason, factor, slip, minimum, commission, tax, category):
    """賣出一筆持倉，回傳入帳現金。"""
    price, shares, amount, fee, duty = _sale(trades, k, t, raw, factor, slip, minimum, commission, tax, category)
    trades[k]["exit_row"], trades[k]["reason"] = t, reason
    trades[k]["exit_price"], trades[k]["exit_shares"], trades[k]["exit_amount"] = price, shares, amount
    trades[k]["exit_commission"], trades[k]["exit_tax"], trades[k]["exit_slippage"] = fee, duty, shares * raw * slip
    trades[k]["last_price"] = price
    trades[k]["profit"] = amount - (fee + duty) - (trades[k]["entry_amount"] + trades[k]["entry_cost"])
    return amount - fee - duty


@njit(nogil=True, cache=True)
def _drop(at, n, held, peak, pending, last_row, last_close):
    """移除第 `at` 個持倉，其餘維持買進順序；回傳剩餘檔數。"""
    for i in range(at, n - 1):
        held[i], peak[i], pending[i] = held[i + 1], peak[i + 1], pending[i + 1]
        last_row[i], last_close[i] = last_row[i + 1], last_close[i + 1]
    return n - 1
