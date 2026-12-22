"""技術指標參考實作（定義見 contracts/indicators.json）。

只用標準庫、逐根迴圈，寫法以「和定義一一對應」為優先，不求效能。
用途：產生 contracts/fixtures/indicators/ 的黃金樣本；正式實作（kstock.indicators、web/src/indicators）
必須與樣本一致（|a−b| ≤ 1e-9·max(1,|b|)）。正式程式不得 import 本模組（rule: contract-tools-not-imported）。

共同規則：
- 輸入是依時間排序的 K 棒序列（以「根」計，不是日曆日；停牌日沒有 K 棒，不影響計算）。
- 輸入不得含 None／NaN：呼叫端須先剔除無價的 K 棒；遇到即 raise。
- 暖機期間輸出 None（JSON 為 null）；長度不足暖機根數時整段為 None。
- 遞迴式的運算順序依本檔寫法；改變運算順序可能產生 1e-15 量級差異，仍在容許誤差內。
"""

from __future__ import annotations

import math

Series = list[float]
Out = list[float | None]


def _check(xs: Series, name: str = "input") -> None:
    for i, v in enumerate(xs):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            raise ValueError(f"{name}[{i}] 為缺值；指標輸入不得含 None/NaN")


def _check_period(n: int, name: str = "n") -> None:
    if not isinstance(n, int) or n < 1:
        raise ValueError(f"{name} 必須是 ≥ 1 的整數，收到 {n!r}")


def sma(xs: Series, n: int) -> Out:
    """簡單移動平均：最近 n 根的算術平均；前 n−1 根為 None。"""
    _check(xs)
    _check_period(n)
    out: Out = [None] * len(xs)
    for i in range(n - 1, len(xs)):
        out[i] = sum(xs[i - n + 1 : i + 1]) / n
    return out


def _ema_from(xs: Out, n: int) -> Out:
    """對「前段可能為 None、之後連續有值」的序列做 EMA（以第一段 n 個有值的 SMA 為種子）。"""
    out: Out = [None] * len(xs)
    start = next((i for i, v in enumerate(xs) if v is not None), None)
    if start is None or len(xs) - start < n:
        return out
    alpha = 2.0 / (n + 1)
    seed_end = start + n - 1
    prev = sum(xs[start : seed_end + 1]) / n
    out[seed_end] = prev
    for i in range(seed_end + 1, len(xs)):
        prev = alpha * xs[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def ema(xs: Series, n: int) -> Out:
    """指數移動平均：α = 2/(n+1)；第 n 根（索引 n−1）以前 n 根 SMA 為種子，之後 e = α·x + (1−α)·e₋₁。"""
    _check(xs)
    _check_period(n)
    return _ema_from(list(xs), n)


def boll(xs: Series, n: int, k: float) -> dict[str, Out]:
    """布林通道：mid = SMA(n)；sd = 同一視窗的母體標準差（除以 n）；upper/lower = mid ± k·sd。"""
    _check(xs)
    _check_period(n)
    mid = sma(xs, n)
    upper: Out = [None] * len(xs)
    lower: Out = [None] * len(xs)
    for i in range(n - 1, len(xs)):
        window = xs[i - n + 1 : i + 1]
        sd = math.sqrt(sum((v - mid[i]) ** 2 for v in window) / n)
        upper[i] = mid[i] + k * sd
        lower[i] = mid[i] - k * sd
    return {"mid": mid, "upper": upper, "lower": lower}


def macd(xs: Series, fast: int, slow: int, signal: int) -> dict[str, Out]:
    """MACD：dif = EMA(fast) − EMA(slow)；signal = dif 的 EMA(signal)（以 dif 第一段 signal 個值的 SMA 為種子）；
    hist = dif − signal（不乘 2）。dif 自索引 slow−1 起有值，signal／hist 自索引 slow+signal−2 起有值。"""
    _check(xs)
    for name, value in (("fast", fast), ("slow", slow), ("signal", signal)):
        _check_period(value, name)
    if fast >= slow:
        raise ValueError("fast 必須小於 slow")
    ef, es = ema(xs, fast), ema(xs, slow)
    dif: Out = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    sig = _ema_from(dif, signal)
    hist: Out = [None if a is None or b is None else a - b for a, b in zip(dif, sig)]
    return {"dif": dif, "signal": sig, "hist": hist}


def rsi(xs: Series, n: int) -> Out:
    """RSI（Wilder）：d_i = x_i − x_{i−1}（i ≥ 1），gain = max(d,0)、loss = max(−d,0)。
    索引 n：avg = 前 n 個 gain／loss 的算術平均；之後 avg = (avg₋₁·(n−1) + 當根值) / n。
    RSI = 100 − 100/(1 + avg_gain/avg_loss)；avg_loss == 0 時：avg_gain > 0 → 100，否則 → 50。"""
    _check(xs)
    _check_period(n)
    out: Out = [None] * len(xs)
    if len(xs) <= n:
        return out
    gains = [max(xs[i] - xs[i - 1], 0.0) for i in range(1, len(xs))]
    losses = [max(xs[i - 1] - xs[i], 0.0) for i in range(1, len(xs))]
    avg_g = sum(gains[:n]) / n
    avg_l = sum(losses[:n]) / n
    out[n] = _rsi_value(avg_g, avg_l)
    for i in range(n + 1, len(xs)):
        avg_g = (avg_g * (n - 1) + gains[i - 1]) / n
        avg_l = (avg_l * (n - 1) + losses[i - 1]) / n
        out[i] = _rsi_value(avg_g, avg_l)
    return out


def _rsi_value(avg_g: float, avg_l: float) -> float:
    if avg_l == 0.0:
        return 100.0 if avg_g > 0.0 else 50.0
    return 100.0 - 100.0 / (1.0 + avg_g / avg_l)


def kd(high: Series, low: Series, close: Series, n: int, k_smooth: int, d_smooth: int) -> dict[str, Out]:
    """KD（台股慣例）：RSV = (C − 最近 n 根最低) / (最近 n 根最高 − 最低) × 100，最高 == 最低時 RSV = 50。
    K = K₋₁·(k_smooth−1)/k_smooth + RSV/k_smooth；D = D₋₁·(d_smooth−1)/d_smooth + K/d_smooth；
    K、D 的初值為 50，自索引 n−1 起輸出。"""
    for name, xs in (("high", high), ("low", low), ("close", close)):
        _check(xs, name)
    for name, value in (("n", n), ("k_smooth", k_smooth), ("d_smooth", d_smooth)):
        _check_period(value, name)
    if not len(high) == len(low) == len(close):
        raise ValueError("high/low/close 長度必須一致")
    k_out: Out = [None] * len(close)
    d_out: Out = [None] * len(close)
    k_prev, d_prev = 50.0, 50.0
    for i in range(n - 1, len(close)):
        hh = max(high[i - n + 1 : i + 1])
        ll = min(low[i - n + 1 : i + 1])
        rsv = 50.0 if hh == ll else (close[i] - ll) / (hh - ll) * 100.0
        k_prev = k_prev * (k_smooth - 1) / k_smooth + rsv / k_smooth
        d_prev = d_prev * (d_smooth - 1) / d_smooth + k_prev / d_smooth
        k_out[i], d_out[i] = k_prev, d_prev
    return {"k": k_out, "d": d_out}


def vol_ma(volume: Series, short: int, long: int) -> dict[str, Out]:
    """成交量均線：volume（股）的 SMA(short) 與 SMA(long)；量柱本身即輸入，不另輸出。"""
    _check(volume, "volume_shares")
    return {"ma_short": sma(volume, short), "ma_long": sma(volume, long)}


def bias(xs: Series, n: int) -> Out:
    """乖離率（%）：(x − SMA(n)) / SMA(n) × 100。"""
    return [None if m is None else (x - m) / m * 100.0 for x, m in zip(xs, sma(xs, n))]


def _check_hlc(high: Series, low: Series, close: Series) -> None:
    for name, xs in (("high", high), ("low", low), ("close", close)):
        _check(xs, name)
    if not len(high) == len(low) == len(close):
        raise ValueError("high/low/close 長度必須一致")


def wr(high: Series, low: Series, close: Series, n: int) -> Out:
    """威廉指標：(C − 最近 n 根最高) / (最高 − 最低) × 100，範圍 −100～0；最高 == 最低時取 −50。"""
    _check_hlc(high, low, close)
    _check_period(n)
    out: Out = [None] * len(close)
    for i in range(n - 1, len(close)):
        hh = max(high[i - n + 1 : i + 1])
        ll = min(low[i - n + 1 : i + 1])
        out[i] = -50.0 if hh == ll else (close[i] - hh) / (hh - ll) * 100.0
    return out


def _true_range(high: Series, low: Series, close: Series) -> Series:
    """TR = max(高−低, |高−昨收|, |低−昨收|)；首根沒有昨收，取高−低。"""
    return [
        high[i] - low[i]
        if i == 0
        else max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        for i in range(len(close))
    ]


def _wilder(xs: Series, n: int) -> Out:
    """Wilder 平滑：索引 n−1 為前 n 個的平均，之後 s = (s₋₁·(n−1) + x) / n。"""
    out: Out = [None] * len(xs)
    if len(xs) < n:
        return out
    prev = out[n - 1] = sum(xs[:n]) / n
    for i in range(n, len(xs)):
        prev = out[i] = (prev * (n - 1) + xs[i]) / n
    return out


def atr(high: Series, low: Series, close: Series, n: int, smooth: str) -> Out:
    """ATR：TR 的簡單平均（sma）或 Wilder 平滑（wilder）；兩者都自索引 n−1 起有值。"""
    _check_hlc(high, low, close)
    _check_period(n)
    if smooth not in ("sma", "wilder"):
        raise ValueError(f"smooth 必須是 sma 或 wilder，收到 {smooth!r}")
    tr = _true_range(high, low, close)
    return sma(tr, n) if smooth == "sma" else _wilder(tr, n)


def dmi(high: Series, low: Series, close: Series, n: int, adx_smooth: int) -> dict[str, Out]:
    """DMI：TR、±DM 自索引 1 起，Wilder 平滑；±DI 自索引 n、ADX 自索引 n+adx_smooth−1 起有值。"""
    _check_hlc(high, low, close)
    _check_period(n)
    _check_period(adx_smooth, "adx_smooth")
    size = len(close)
    plus_dm, minus_dm = [], []
    for i in range(1, size):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
    smoothed = [_wilder(xs, n) for xs in (plus_dm, minus_dm, _true_range(high, low, close)[1:])]
    plus_di: Out = [None] * size
    minus_di: Out = [None] * size
    dx: Series = []
    for i, (p, m, tr) in enumerate(zip(*smoothed), start=1):
        if tr is None:
            continue
        plus_di[i] = 0.0 if tr == 0 else p / tr * 100.0
        minus_di[i] = 0.0 if tr == 0 else m / tr * 100.0
        total = plus_di[i] + minus_di[i]
        dx.append(0.0 if total == 0 else abs(plus_di[i] - minus_di[i]) / total * 100.0)
    adx = ([None] * n + _wilder(dx, adx_smooth))[:size]
    return {"plus_di": plus_di, "minus_di": minus_di, "adx": adx}


def obv(close: Series, volume: Series) -> Out:
    """OBV：首根 0；收盤高於昨收加當日量、低於則減、相等不變。"""
    _check(close, "close")
    _check(volume, "volume_shares")
    if len(close) != len(volume):
        raise ValueError("close/volume_shares 長度必須一致")
    out: Out = []
    total = 0.0
    for i in range(len(close)):
        if i > 0 and close[i] > close[i - 1]:
            total += volume[i]
        elif i > 0 and close[i] < close[i - 1]:
            total -= volume[i]
        out.append(total)
    return out


def compute(indicator: str, params: dict, bars: dict[str, Series]) -> dict[str, Out]:
    """依指標目錄的 id 與參數計算；bars 為欄式 OHLCV（open/high/low/close/volume_shares）。"""
    if indicator == "sma":
        return {"value": sma(bars[params["source"]], params["n"])}
    if indicator == "ema":
        return {"value": ema(bars[params["source"]], params["n"])}
    if indicator == "boll":
        return boll(bars[params["source"]], params["n"], params["k"])
    if indicator == "macd":
        return macd(bars[params["source"]], params["fast"], params["slow"], params["signal"])
    if indicator == "rsi":
        return {"value": rsi(bars[params["source"]], params["n"])}
    if indicator == "kd":
        return kd(bars["high"], bars["low"], bars["close"], params["n"], params["k_smooth"], params["d_smooth"])
    if indicator == "vol_ma":
        return vol_ma(bars["volume_shares"], params["short"], params["long"])
    if indicator == "bias":
        return {"value": bias(bars[params["source"]], params["n"])}
    if indicator == "wr":
        return {"value": wr(bars["high"], bars["low"], bars["close"], params["n"])}
    if indicator == "atr":
        return {"value": atr(bars["high"], bars["low"], bars["close"], params["n"], params["smooth"])}
    if indicator == "dmi":
        return dmi(bars["high"], bars["low"], bars["close"], params["n"], params["adx_smooth"])
    if indicator == "obv":
        return {"value": obv(bars["close"], bars["volume_shares"])}
    raise KeyError(f"未知指標：{indicator}")
