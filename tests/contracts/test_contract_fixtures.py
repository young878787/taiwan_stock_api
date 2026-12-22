"""黃金樣本：可由腳本逐位元組重產；參考實作的手算值、邊界與不變量。"""

from __future__ import annotations

import math
import re

import pytest
from contracts_support import CONTRACTS, load_json  # 必須先 import：它把 contracts/tools 加進 sys.path

import adjust_ref  # noqa: E402  （以下為 contracts/tools 的參考實作）
import gen_fixtures  # noqa: E402
import indicators_ref  # noqa: E402
import kbr1  # noqa: E402
import resample_ref  # noqa: E402

FIXTURES = CONTRACTS / "fixtures"


def test_fixtures_regenerate_byte_for_byte():
    assert gen_fixtures.check(gen_fixtures.build_all()) == []


def test_fixture_generator_is_deterministic():
    assert gen_fixtures.build_all() == gen_fixtures.build_all()


# ---------------------------------------------------------------- KBR1


def _manifest() -> dict:
    return load_json(FIXTURES / "kbr" / "manifest.json")


@pytest.mark.parametrize("case", [c for c in _manifest()["cases"] if c["valid"]], ids=lambda c: c["file"])
def test_kbr_valid_samples_decode_to_manifest(case):
    data = (FIXTURES / "kbr" / case["file"]).read_bytes()
    assert len(data) == case["byte_length"] == 16 + 20 * case["n"] + case["padding"] + 16 * case["n"]
    assert (16 + 20 * case["n"] + case["padding"]) % 8 == 0, "float64 區段必須 8 bytes 對齊"
    decoded = kbr1.decode(data)
    assert decoded["n"] == case["n"]
    assert decoded["columns"] == case["columns"]
    assert kbr1.encode(case["columns"]) == data


@pytest.mark.parametrize("case", [c for c in _manifest()["cases"] if not c["valid"]], ids=lambda c: c["file"])
def test_kbr_invalid_samples_raise_stable_code(case):
    with pytest.raises(kbr1.KBRError) as exc:
        kbr1.decode((FIXTURES / "kbr" / case["file"]).read_bytes())
    assert exc.value.code == case["error"]


def test_kbr_header_layout_little_endian():
    data = (FIXTURES / "kbr" / "basic_4.kbr").read_bytes()
    assert data[:4] == b"KBR1"
    assert int.from_bytes(data[4:8], "little") == 4
    assert int.from_bytes(data[8:12], "little") == 100
    assert int.from_bytes(data[12:16], "little") == 0
    first_day = int.from_bytes(data[16:20], "little", signed=True)
    assert first_day == 20802  # 2026-12-15 距 1970-01-01 的日數


def _cols(**over):
    base = {"date": ["2026-12-18"], "open": [10.0], "high": [10.0], "low": [10.0], "close": [10.0],
            "volume_shares": [1000.0], "turnover_twd": [10000.0]}
    return {**base, **over}


@pytest.mark.parametrize(
    ("columns", "code"),
    [
        (_cols(close=[10.005]), "not_cent"),
        (_cols(close=[21474836.48]), "range"),
        (_cols(date=["2026-12-18", "2026-12-18"], open=[1.0, 1.0], high=[1.0, 1.0], low=[1.0, 1.0],
               close=[1.0, 1.0], volume_shares=[1.0, 1.0], turnover_twd=[1.0, 1.0]), "order"),
        (_cols(open=[10.0, 11.0]), "shape"),
    ],
    ids=["not_cent", "range", "order", "shape"],
)
def test_kbr_encoder_rejects_bad_input(columns, code):
    with pytest.raises(kbr1.KBRError) as exc:
        kbr1.encode(columns)
    assert exc.value.code == code


# ---------------------------------------------------------------- 指標


def _warmup_index(expr: str, params: dict) -> int:
    total, sign = 0, 1
    for token in re.findall(r"[a-z_]+|\d+|[+\-]", expr):
        if token in "+-":
            sign = 1 if token == "+" else -1
        else:
            total += sign * (int(token) if token.isdigit() else params[token])
    return total


INDICATOR_FILES = sorted((FIXTURES / "indicators").glob("*.json"))


@pytest.mark.parametrize("path", INDICATOR_FILES, ids=lambda p: p.stem)
def test_indicator_fixture_warmup_matches_catalog(path):
    """第一個非 null 的索引＝目錄 warmup 運算式（序列不夠長則整段 null）；之後不得再出現 null。"""
    catalog = {i["id"]: i for i in load_json(CONTRACTS / "indicators.json")["indicators"]}
    fx = load_json(path)
    n = len(fx["bars"]["date"])
    for res in fx["results"]:
        spec = catalog[res["indicator"]]
        assert sorted(res["outputs"]) == sorted(o["name"] for o in spec["outputs"])
        for out, values in res["outputs"].items():
            assert len(values) == n
            w = _warmup_index(spec["warmup"][out], res["params"])
            assert all(v is None for v in values[: min(w, n)]), (res["indicator"], res["params"], out)
            assert all(v is not None and math.isfinite(v) for v in values[w:]), (res["indicator"], res["params"], out)


def test_ema_seed_is_sma_then_recursive():
    xs = [1.0, 2.0, 3.0, 4.0, 5.0]
    out = indicators_ref.ema(xs, 3)
    assert out[:2] == [None, None]
    assert out[2] == pytest.approx(2.0)
    assert out[3] == pytest.approx(0.5 * 4 + 0.5 * 2.0)
    assert out[4] == pytest.approx(0.5 * 5 + 0.5 * 3.0)


def test_rsi_edge_cases():
    assert indicators_ref.rsi([5.0] * 5, 2)[2:] == [50.0, 50.0, 50.0]
    assert indicators_ref.rsi([1.0, 2.0, 3.0, 4.0], 2)[2:] == [100.0, 100.0]
    assert indicators_ref.rsi([4.0, 3.0, 2.0, 1.0], 2)[2:] == [0.0, 0.0]
    # 手算：d = +1, −1, +2；索引 2：avg_g = 0.5、avg_l = 0.5 → 50；索引 3：avg_g = (0.5+2)/2、avg_l = 0.25
    out = indicators_ref.rsi([10.0, 11.0, 10.0, 12.0], 2)
    assert out[2] == pytest.approx(50.0)
    assert out[3] == pytest.approx(100 - 100 / (1 + 1.25 / 0.25))


def test_kd_flat_range_uses_rsv_50_and_starts_from_50():
    out = indicators_ref.kd([10.0] * 4, [10.0] * 4, [10.0] * 4, 3, 3, 3)
    assert out["k"] == [None, None, 50.0, 50.0]
    assert out["d"] == [None, None, 50.0, 50.0]
    rising = indicators_ref.kd([1.0, 2.0, 3.0], [0.0, 1.0, 2.0], [1.0, 2.0, 3.0], 3, 3, 3)
    assert rising["k"][2] == pytest.approx(50 * 2 / 3 + 100 / 3)  # RSV = (3−0)/(3−0)×100


def test_boll_uses_population_std():
    out = indicators_ref.boll([1.0, 2.0, 3.0], 3, 1.0)
    assert out["upper"][2] == pytest.approx(2.0 + math.sqrt(2 / 3))


def test_macd_hist_is_dif_minus_signal_without_doubling():
    fx = load_json(FIXTURES / "indicators" / "synthetic_120.json")
    res = next(r for r in fx["results"] if r["indicator"] == "macd" and r["params"]["fast"] == 12)
    o = res["outputs"]
    assert next(i for i, v in enumerate(o["signal"]) if v is not None) == 33
    for d, s, h in zip(o["dif"], o["signal"], o["hist"]):
        if h is not None:
            assert h == pytest.approx(d - s, abs=1e-12)


def test_bias_and_wr_hand_computed():
    assert indicators_ref.bias([10.0, 11.0, 12.0], 2) == [None, pytest.approx(100 / 21), pytest.approx(100 / 23)]
    high, low = [10.0, 12.0, 11.0], [8.0, 9.0, 9.0]
    # 收在最高 → 0、收在最低 → −100；窗內全距 8～12
    assert indicators_ref.wr(high, low, [9.0, 12.0, 9.0], 2) == [None, 0.0, pytest.approx(-100.0)]
    assert indicators_ref.wr([5.0] * 3, [5.0] * 3, [5.0] * 3, 2) == [None, -50.0, -50.0]


def test_atr_uses_previous_close_gap_in_both_smoothings():
    # 第 2 根跳空：高 14、低 13，昨收 10 → TR = 4；TR 序列為 2、4、1
    bars = ([11.0, 14.0, 14.0], [9.0, 13.0, 13.0], [10.0, 13.5, 13.5])
    assert indicators_ref.atr(*bars, 2, "sma") == [None, 3.0, 2.5]
    assert indicators_ref.atr(*bars, 2, "wilder") == [None, 3.0, 2.0]
    assert indicators_ref.atr(*bars, 1, "wilder") == [2.0, 4.0, 1.0]


def test_dmi_hand_computed_and_flat():
    # +DM = 2、0；−DM = 0、3；TR = 3、4（昨收 9、11）
    out = indicators_ref.dmi([10.0, 12.0, 11.0], [8.0, 9.0, 6.0], [9.0, 11.0, 7.0], 1, 1)
    assert out["plus_di"] == [None, pytest.approx(200 / 3), 0.0]
    assert out["minus_di"] == [None, 0.0, pytest.approx(60.0)]
    assert out["adx"] == [None, pytest.approx(100.0), pytest.approx(100.0)]
    flat = indicators_ref.dmi([5.0] * 4, [5.0] * 4, [5.0] * 4, 2, 2)
    assert flat == {"plus_di": [None, None, 0.0, 0.0], "minus_di": [None, None, 0.0, 0.0], "adx": [None, None, None, 0.0]}
    # 上移與下移相等時兩邊都不算
    tie = indicators_ref.dmi([10.0, 11.0], [8.0, 7.0], [9.0, 9.0], 1, 1)
    assert (tie["plus_di"][1], tie["minus_di"][1]) == (0.0, 0.0)


def test_obv_starts_from_zero_and_ignores_unchanged_close():
    assert indicators_ref.obv([10.0, 11.0, 11.0, 9.0], [100.0, 200.0, 300.0, 50.0]) == [0.0, 200.0, 200.0, 150.0]


@pytest.mark.parametrize("bad", [[1.0, None, 3.0], [1.0, float("nan"), 3.0]], ids=["none", "nan"])
def test_indicators_reject_missing_input(bad):
    with pytest.raises(ValueError):
        indicators_ref.sma(bad, 2)


def test_short_series_all_null_under_defaults():
    fx = load_json(FIXTURES / "indicators" / "short_5.json")
    ema20 = next(r for r in fx["results"] if r["indicator"] == "ema" and r["params"]["n"] == 20)
    assert ema20["outputs"]["value"] == [None] * 5


# ---------------------------------------------------------------- 復權


def _adjust_fixture() -> dict:
    return load_json(FIXTURES / "adjust" / "dividend_and_stock_dividend.json")


def test_forward_keeps_latest_and_backward_keeps_earliest():
    fx = _adjust_fixture()
    fwd, bwd = fx["expected"]["forward"], fx["expected"]["backward"]
    assert fwd["close"][-1] == fx["bars"]["close"][-1]
    assert bwd["close"][0] == fx["bars"]["close"][0]
    assert fwd["factor"][-1] == 1.0 and bwd["factor"][0] == 1.0


def test_forward_and_backward_differ_by_constant_ratio():
    """兩種復權只差一個常數倍（全部事件 r_e 的連乘），報酬率序列完全相同。"""
    fx = _adjust_fixture()
    total = math.prod(adjust_ref.event_ratio(e) for e in fx["events"])
    for f, b in zip(fx["expected"]["forward"]["factor"], fx["expected"]["backward"]["factor"]):
        assert f / b == pytest.approx(total, rel=1e-12)


def test_ex_date_return_neutralises_cash_dividend():
    """除息日：前一日收盤→除息日參考價的原始跌幅，復權後為 0。"""
    fx = _adjust_fixture()
    bars, fwd = fx["bars"], fx["expected"]["forward"]
    i = bars["date"].index("2026-06-04")
    raw_ref_return = 99.5 / bars["close"][i - 1] - 1
    assert raw_ref_return < 0
    adj_prev = fwd["close"][i - 1]
    assert 99.5 * fwd["factor"][i] / adj_prev - 1 == pytest.approx(0.0, abs=1e-12)


def test_anchor_on_halt_day_and_future_converts():
    fx = _adjust_fixture()
    by_time = {a["time"]: a for a in fx["expected"]["anchors_forward"]}
    assert by_time["2026-07-01"]["display_price"] == 95.0  # 所有事件之後 → 因子 1
    halt = by_time["2026-06-09"]  # 停牌日（無 K 棒），只受 2026-06-11 事件影響
    assert halt["display_price"] == pytest.approx(100.0 * 90.91 / 100.0)


# ---------------------------------------------------------------- 週／月重採樣


def _resample_fixture() -> dict:
    return load_json(FIXTURES / "resample" / "weekly_monthly.json")


def test_resample_weekly_hand_computed():
    """手算：跨年同一 ISO 週（12-29、12-31、01-02）、整週無成交、未走完的當週。"""
    w = _resample_fixture()["expected"]["none"]["1w"]
    i = w["first_date"].index("2025-12-29")
    assert (w["date"][i], w["open"][i], w["high"][i], w["low"][i], w["close"][i]) == ("2026-01-02", 51.0, 54.0, 50.6, 52.4)
    assert w["volume_shares"][i] == 950000 + 1100000 + 700123
    j = w["date"].index("2026-01-20")
    assert [w[c][j] for c in ("open", "high", "low", "close")] == [None] * 4
    assert w["volume_shares"][j] == 0.0 and w["turnover_twd"][j] is None
    assert w["date"][w["first_date"].index("2026-01-26")] == "2026-01-30"  # 無成交日仍決定桶尾日期
    assert w["close"][w["first_date"].index("2026-01-26")] == 47.3
    assert w["provisional"] == [False] * (len(w["date"]) - 1) + [True]


def test_resample_monthly_splits_week_at_month_boundary():
    m = _resample_fixture()["expected"]["none"]["1mo"]
    assert m["date"] == ["2025-12-31", "2026-01-30", "2026-02-03"]
    assert (m["open"][0], m["close"][0], m["open"][1], m["close"][1]) == (50.0, 53.0, 53.0, 47.3)


def test_resample_must_adjust_before_bucketing():
    """除息落在週中：先復權再重採樣，與「先重採樣再乘桶尾因子」的高點不同。"""
    fx = _resample_fixture()
    fwd, raw = fx["expected"]["forward"]["1w"], fx["expected"]["none"]["1w"]
    k = raw["first_date"].index("2026-01-05")
    assert raw["high"][k] == 53.0
    assert fwd["high"][k] == pytest.approx(50.8)  # 53.0 × 49.9/52.4 = 50.47 < 除息後高點 50.8
    assert fwd["volume_shares"] == raw["volume_shares"]


def test_resample_conserves_volume_and_rejects_unsorted():
    fx = _resample_fixture()
    for interval in ("1w", "1mo"):
        assert sum(fx["expected"]["none"][interval]["volume_shares"]) == sum(fx["bars"]["volume_shares"])
    bad = {k: v[::-1] for k, v in fx["bars"].items()}
    with pytest.raises(ValueError):
        resample_ref.resample(bad, "1w")


# ---------------------------------------------------------------- 最後交易日行情


def test_quotes_hand_computed():
    cases = {c["name"]: c["expected"] for c in load_json(FIXTURES / "quotes" / "daily_quotes.json")["cases"]}

    def pick(name, *keys):
        return tuple(cases[name][k] for k in keys)

    # 31 個先前交易日的第 2～31 列：1,010,000～1,300,000 等差，平均 1,155,000
    assert pick("normal_up", "close", "base", "change", "avg_volume_30d_shares") == (115.5, 115.0, 0.5, 1_155_000.0)
    assert pick("exactly_29_prior", "avg_volume_30d_shares") == (None,)
    assert pick("volume_missing_in_window", "avg_volume_30d_shares") == (None,)
    assert pick("ex_dividend", "base", "change", "ex_dividend") == (95.0, 1.0, True)
    assert pick("ex_dividend_yesterday", "base", "change", "ex_dividend") == (96.0, 1.0, False)
    assert pick("resumed_after_halt", "base", "change", "ex_dividend") == (26.0, 1.5, True)
    assert pick("resumed_after_no_trade_rows", "base", "change") == (30.0, 1.5)
    assert pick("no_trade_today", "date", "close", "base", "change", "volume_shares") == ("2026-12-17", None, 31.0, None, 0.0)
    assert pick("first_listing_day", "base", "change", "change_pct") == (None, None, None)
    assert pick("provisional_volume", "change", "volume_shares", "provisional") == (0.0, None, True)
    assert pick("delisted", "date", "change") == ("2022-08-02", -0.06)
