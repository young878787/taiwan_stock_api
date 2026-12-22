"""性質測試：無前視、暖機位置、長序列與大週期對定義直譯的比對。"""

from __future__ import annotations

import math
import random

import polars as pl
import pytest

from kstock import indicators

# 各指標除預設外的邊界參數組（最小週期、最大週期、退化平滑）
PARAM_SETS: dict[str, list[dict]] = {
    "sma": [{}, {"n": 1}, {"n": 500}],
    "ema": [{}, {"n": 1}, {"n": 500}],
    "boll": [{}, {"n": 2}, {"n": 500}],
    "macd": [{}, {"fast": 1, "slow": 2, "signal": 1}, {"fast": 200, "slow": 500, "signal": 200}],
    "rsi": [{}, {"n": 1}, {"n": 200}],
    "kd": [{}, {"n": 1, "k_smooth": 1, "d_smooth": 1}, {"n": 200, "k_smooth": 50, "d_smooth": 50}],
    "vol_ma": [{}, {"short": 1, "long": 1}, {"short": 500, "long": 500}],
    "bias": [{}, {"n": 1}, {"n": 500}],
    "wr": [{}, {"n": 1}, {"n": 200}],
    "atr": [{}, {"n": 1}, {"smooth": "wilder"}, {"n": 200, "smooth": "wilder"}],
    "dmi": [{}, {"n": 1, "adx_smooth": 1}, {"n": 200, "adx_smooth": 200}],
    "obv": [{}],
}
CASES = [
    pytest.param(indicator, params, id=f"{indicator}-{'-'.join(str(v) for v in params.values()) or 'default'}")
    for indicator, sets in PARAM_SETS.items()
    for params in sets
]


def _random_bars(n: int, seed: int = 7) -> pl.DataFrame:
    rng = random.Random(seed)
    cols: dict[str, list] = {k: [] for k in ("open", "high", "low", "close", "volume_shares")}
    price = 600.0
    for i in range(n):
        flat = 800 <= i < 1400  # 長段一字盤：滾動／遞迴殘差最容易在這裡露出
        if not flat:
            price = max(1.0, round(price * (1 + rng.uniform(-0.1, 0.1)), 2))
        o = price if flat else round(price * (1 + rng.uniform(-0.01, 0.01)), 2)
        cols["open"].append(o)
        cols["high"].append(price if flat else round(max(o, price) * 1.01, 2))
        cols["low"].append(price if flat else round(min(o, price) * 0.99, 2))
        cols["close"].append(price)
        cols["volume_shares"].append(0 if flat else rng.randrange(0, 500_000_000))
    return pl.DataFrame(cols)


BARS = _random_bars(1500)


@pytest.mark.parametrize(("indicator", "params"), CASES)
def test_first_non_null_index_equals_warmup(indicator, params):
    out = indicators.compute(indicator, BARS, params)
    for name, start in indicators.warmup_by_output(indicator, params).items():
        values = out[name].to_list()
        assert values[:start] == [None] * start, name
        assert all(v is not None and math.isfinite(v) for v in values[start:]), name


@pytest.mark.parametrize(("indicator", "params"), CASES)
def test_no_lookahead_truncating_tail_keeps_prefix(indicator, params):
    full = indicators.compute(indicator, BARS, params)
    warm = indicators.warmup(indicator, params)
    for cut in {1, warm, warm + 1, 900, BARS.height - 1}:
        part = indicators.compute(indicator, BARS.head(cut), params)
        assert part.equals(full.head(cut)), f"前 {cut} 根受後續資料影響"


@pytest.mark.parametrize("indicator", list(PARAM_SETS))
def test_length_shorter_than_warmup_is_all_null(indicator):
    params = PARAM_SETS[indicator][-1]
    starts = indicators.warmup_by_output(indicator, params)
    length = min(starts.values())
    out = indicators.compute(indicator, BARS.head(length), params)
    assert out.height == length
    assert all(out[name].null_count() == length for name in starts)


# ---------------------------------------------------------------- 定義直譯比對（樣本只有 120 根，這裡補長序列）


def _sma(xs, n):
    return [None if i < n - 1 else math.fsum(xs[i - n + 1 : i + 1]) / n for i in range(len(xs))]


def _smoothed(xs, n, alpha):
    """前段可有 None；以第一段 n 個值的平均為種子後遞迴。"""
    out = [None] * len(xs)
    start = next((i for i, v in enumerate(xs) if v is not None), len(xs))
    if len(xs) - start < n:
        return out
    prev = out[start + n - 1] = math.fsum(xs[start : start + n]) / n
    for i in range(start + n, len(xs)):
        prev = out[i] = alpha * xs[i] + (1 - alpha) * prev
    return out


def _sub(a, b):
    return [None if x is None or y is None else x - y for x, y in zip(a, b)]


def _naive(indicator, p, bars):
    cols = {c: [float(v) for v in bars[c].to_list()] for c in bars.columns}
    size = bars.height
    if indicator == "vol_ma":
        return {"ma_short": _sma(cols["volume_shares"], p["short"]), "ma_long": _sma(cols["volume_shares"], p["long"])}
    if indicator == "kd":
        n, ks, ds = p["n"], p["k_smooth"], p["d_smooth"]
        k_out, d_out, k, d = [None] * size, [None] * size, 50.0, 50.0
        for i in range(n - 1, size):
            hi, lo = max(cols["high"][i - n + 1 : i + 1]), min(cols["low"][i - n + 1 : i + 1])
            rsv = 50.0 if hi == lo else (cols["close"][i] - lo) / (hi - lo) * 100
            k = k * (ks - 1) / ks + rsv / ks
            d = d * (ds - 1) / ds + k / ds
            k_out[i], d_out[i] = k, d
        return {"k": k_out, "d": d_out}
    high, low, close = cols["high"], cols["low"], cols["close"]
    if indicator == "obv":
        steps = [(close[i] > close[i - 1]) - (close[i] < close[i - 1]) if i else 0 for i in range(size)]
        return {"value": [math.fsum(s * v for s, v in zip(steps[: i + 1], cols["volume_shares"])) for i in range(size)]}
    if indicator == "wr":
        ranges = [(max(high[max(0, i - p["n"] + 1) : i + 1]), min(low[max(0, i - p["n"] + 1) : i + 1])) for i in range(size)]
        return {
            "value": [
                None if i < p["n"] - 1 else -50.0 if hi == lo else -100 * (hi - close[i]) / (hi - lo)
                for i, (hi, lo) in enumerate(ranges)
            ]
        }
    if indicator in ("atr", "dmi"):
        # 等價定義：真實波幅＝把昨收併入今日高低後的全距
        tr = [high[0] - low[0]] + [max(high[i], close[i - 1]) - min(low[i], close[i - 1]) for i in range(1, size)]
        if indicator == "atr":
            return {"value": _sma(tr, p["n"]) if p["smooth"] == "sma" else _smoothed(tr, p["n"], 1 / p["n"])}
        moves = [(high[i] - high[i - 1], low[i - 1] - low[i]) for i in range(1, size)]
        plus = _smoothed([None] + [max(u, 0.0) if u > d else 0.0 for u, d in moves], p["n"], 1 / p["n"])
        minus = _smoothed([None] + [max(d, 0.0) if d > u else 0.0 for u, d in moves], p["n"], 1 / p["n"])
        width = _smoothed([None, *tr[1:]], p["n"], 1 / p["n"])
        di = [[None if w is None else 100 * v / w if w else 0.0 for v, w in zip(dm, width)] for dm in (plus, minus)]
        dx = [None if a is None else 100 * abs(a - b) / (a + b) if a + b else 0.0 for a, b in zip(*di)]
        return {"plus_di": di[0], "minus_di": di[1], "adx": _smoothed(dx, p["adx_smooth"], 1 / p["adx_smooth"])}
    x = cols[p["source"]]
    if indicator == "bias":
        return {"value": [None if m is None else 100 * (v / m - 1) for v, m in zip(x, _sma(x, p["n"]))]}
    if indicator == "sma":
        return {"value": _sma(x, p["n"])}
    if indicator == "ema":
        return {"value": _smoothed(x, p["n"], 2 / (p["n"] + 1))}
    if indicator == "boll":
        n, mid = p["n"], _sma(x, p["n"])
        sd = [
            None if m is None else math.sqrt(math.fsum((v - m) ** 2 for v in x[i - n + 1 : i + 1]) / n)
            for i, m in enumerate(mid)
        ]
        band = lambda sign: [None if m is None else m + sign * p["k"] * s for m, s in zip(mid, sd)]  # noqa: E731
        return {"mid": mid, "upper": band(1), "lower": band(-1)}
    if indicator == "macd":
        dif = _sub(_smoothed(x, p["fast"], 2 / (p["fast"] + 1)), _smoothed(x, p["slow"], 2 / (p["slow"] + 1)))
        signal = _smoothed(dif, p["signal"], 2 / (p["signal"] + 1))
        return {"dif": dif, "signal": signal, "hist": _sub(dif, signal)}
    n = p["n"]
    delta = [None] + [x[i] - x[i - 1] for i in range(1, size)]
    gain = _smoothed([None if v is None else max(v, 0.0) for v in delta], n, 1 / n)
    loss = _smoothed([None if v is None else max(-v, 0.0) for v in delta], n, 1 / n)
    return {
        "value": [
            None if g is None else (100.0 if g > 0 else 50.0) if lo == 0 else 100 - 100 / (1 + g / lo)
            for g, lo in zip(gain, loss)
        ]
    }


@pytest.mark.parametrize(("indicator", "params"), CASES)
def test_long_series_matches_definition(indicator, params):
    merged = indicators.validate_params(indicator, params)
    out = indicators.compute(indicator, BARS, params)
    for name, expected in _naive(indicator, merged, BARS).items():
        for i, (actual, want) in enumerate(zip(out[name].to_list(), expected, strict=True)):
            if want is None:
                assert actual is None, f"{name}[{i}]"
            else:
                assert actual is not None and abs(actual - want) <= 1e-9 * max(1.0, abs(want)), (
                    f"{name}[{i}]: {actual} != {want}"
                )
