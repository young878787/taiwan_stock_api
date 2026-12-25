"""產生 contracts/fixtures/ 的黃金樣本（KBR1 位元組、指標、復權、週月重採樣、回測）。只用標準庫，輸出逐位元組可重現。

    uv run python contracts/tools/gen_fixtures.py           # 重產並寫入
    uv run python contracts/tools/gen_fixtures.py --check   # 只比對，不一致則列出並以 1 結束

樣本是契約的一部分：改這支腳本或參考實作而使樣本改變，屬於契約變更（設計文件 §6 變更規則）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import adjust_ref
import backtest_cases
import indicators_ref
import kbr1
import quotes_ref
import resample_ref

CONTRACTS = Path(__file__).resolve().parent.parent
FIXTURES = CONTRACTS / "fixtures"

# 各案例除預設參數外，另驗的參數組（短週期，讓短序列也有非 null 輸出）
EXTRA_PARAMS: dict[str, list[dict]] = {
    "sma": [{"n": 5, "source": "close"}],
    "ema": [{"n": 5, "source": "close"}, {"n": 3, "source": "high"}],
    "boll": [{"n": 5, "k": 1.5, "source": "close"}],
    "macd": [{"fast": 3, "slow": 6, "signal": 2, "source": "close"}],
    "rsi": [{"n": 2, "source": "close"}, {"n": 6, "source": "close"}],
    "kd": [{"n": 3, "k_smooth": 3, "d_smooth": 3}],
    "vol_ma": [{"short": 2, "long": 3}],
    "bias": [{"n": 5, "source": "close"}],
    "wr": [{"n": 3}],
    "atr": [{"n": 14, "smooth": "sma"}, {"n": 3, "smooth": "sma"}, {"n": 3, "smooth": "wilder"}],
    "dmi": [{"n": 3, "adx_smooth": 2}],
}


# ---------------------------------------------------------------- JSON 輸出


def _dumps(obj, indent: int = 0) -> str:
    """純量陣列與小物件放同一行，其餘縮排兩格；輸出固定（不依賴 dict 以外的順序）。"""
    pad, inner = "  " * indent, "  " * (indent + 1)
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        if all(not isinstance(v, dict | list) for v in obj.values()) and len(obj) <= 6:
            return json.dumps(obj, ensure_ascii=False, allow_nan=False)
        items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {_dumps(v, indent + 1)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(obj, list):
        if all(not isinstance(v, dict | list) for v in obj):
            return json.dumps(obj, ensure_ascii=False, allow_nan=False)
        return "[\n" + ",\n".join(f"{inner}{_dumps(v, indent + 1)}" for v in obj) + "\n" + pad + "]"
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def _json_bytes(obj) -> bytes:
    return (_dumps(obj) + "\n").encode("utf-8")


# ---------------------------------------------------------------- 合成資料


class _LCG:
    """明確定義的線性同餘產生器（Numerical Recipes 參數），任何語言都能重現。"""

    def __init__(self, seed: int) -> None:
        self.state = seed % 2**32

    def uniform(self) -> float:
        self.state = (1664525 * self.state + 1013904223) % 2**32
        return self.state / 2**32


def _trading_dates(start: str, count: int, halt_after: int | None = None, halt_days: int = 0) -> list[str]:
    """週一至週五的連續日期；halt_after 根之後跳過 halt_days 個平日（模擬停牌，沒有 K 棒）。"""
    out, d, skipped = [], date.fromisoformat(start), 0
    while len(out) < count:
        if d.weekday() < 5:
            if halt_after is not None and len(out) == halt_after and skipped < halt_days:
                skipped += 1
            else:
                out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _cents(x: float) -> float:
    return round(x * 100) / 100


def synthetic_bars() -> dict[str, list]:
    """120 根：隨機漫步＋第 40 根漲停跳空＋第 61 根停牌 5 日後跳空下跌＋第 80–94 根一字平盤。"""
    rng = _LCG(20261221)
    n = 120
    dates = _trading_dates("2024-01-02", n, halt_after=61, halt_days=5)
    cols: dict[str, list] = {k: [] for k in ("date", "open", "high", "low", "close", "volume_shares")}
    prev = 100.0
    for i in range(n):
        u = [rng.uniform() for _ in range(6)]
        if 80 <= i <= 94:
            o = h = lo = c = prev
        else:
            if i == 40:
                c = _cents(prev * 1.10)
            elif i == 61:
                c = _cents(prev * 0.92)
            else:
                c = _cents(prev * (1 + (u[0] - 0.5) * 0.06))
            o = _cents(prev * (1 + (u[1] - 0.5) * 0.02)) if i else c
            h = _cents(max(o, c) + u[2] * 1.5)
            lo = _cents(min(o, c) - u[3] * 1.5)
        vol = 1000 * int(500 + u[4] * 5000) + int(u[5] * 999)
        for k, v in zip(cols, (dates[i], o, h, lo, c, float(vol))):
            cols[k].append(v)
        prev = c
    return cols


def flat_then_rise_bars() -> dict[str, list]:
    """30 根：前 12 根一字平盤（RSI=50、RSV=50、布林寬度 0），之後每根 +0.5 嚴格上漲（RSI=100）。"""
    dates = _trading_dates("2025-03-03", 30)
    cols: dict[str, list] = {k: [] for k in ("date", "open", "high", "low", "close", "volume_shares")}
    prev = 50.0
    for i, d in enumerate(dates):
        if i < 12:
            o = h = lo = c = 50.0
        else:
            o, c = prev, _cents(prev + 0.5)
            h, lo = c, o
        for k, v in zip(cols, (d, o, h, lo, c, 1_000_000.0)):
            cols[k].append(v)
        prev = c
    return cols


def short_bars() -> dict[str, list]:
    """5 根：預設參數下幾乎全為 null（驗證長度不足時的暖機處理）。"""
    return {
        "date": ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"],
        "open": [1080.0, 1085.0, 1075.0, 1090.0, 1100.0],
        "high": [1090.0, 1095.0, 1085.0, 1105.0, 1110.0],
        "low": [1075.0, 1070.0, 1065.0, 1085.0, 1095.0],
        "close": [1085.0, 1075.0, 1080.0, 1100.0, 1105.0],
        "volume_shares": [25_000_000.0, 31_000_500.0, 18_000_000.0, 40_000_250.0, 22_000_000.0],
    }


# ---------------------------------------------------------------- 樣本建構


def _default_params(spec: dict) -> dict:
    return {p["name"]: p["default"] for p in spec["params"]}


def indicator_case(name: str, description: str, bars: dict[str, list], catalog: dict) -> dict:
    results = []
    for spec in catalog["indicators"]:
        for params in [_default_params(spec), *EXTRA_PARAMS.get(spec["id"], [])]:
            outputs = indicators_ref.compute(spec["id"], params, bars)
            results.append({"indicator": spec["id"], "params": params, "outputs": outputs})
    return {
        "case": name,
        "description": description,
        "catalog_schema_version": catalog["schema_version"],
        "bars": bars,
        "results": results,
    }


def kbr_cases() -> tuple[dict[str, bytes], dict]:
    """KBR1 位元組樣本與 manifest（期望解碼值、長度、雜湊、錯誤代碼）。"""
    basic = {
        "date": ["2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"],
        "open": [1085.0, 1075.0, 1090.0, 0.01],
        "high": [1095.0, 1085.0, 1105.0, 99999.95],
        "low": [1070.0, 1065.0, 1085.0, 0.01],
        "close": [1075.0, 1080.0, 1100.0, 21474836.47],
        "volume_shares": [31000500.0, 18000000.0, 40000250.0, 0.0],
        "turnover_twd": [33356037500.0, 19440000000.0, 44000275000.0, 1.5],
    }
    nulls = {
        "date": ["2008-01-02", "2008-01-03", "2016-02-29"],
        "open": [None, 10.05, 12.3],
        "high": [10.2, 10.1, 12.35],
        "low": [9.9, None, 12.0],
        "close": [10.0, 10.05, 12.15],
        "volume_shares": [None, 123456.0, 1000.0],
        "turnover_twd": [None, None, 12150.0],
    }
    empty = {k: [] for k in basic}
    files: dict[str, bytes] = {}
    cases = []
    for fname, cols, note in (
        ("basic_4.kbr", basic, "n=4：padding 0；含千元價、最小價 0.01、int32 上限價 21474836.47"),
        ("nulls_3.kbr", nulls, "n=3：padding 4；價格缺值 INT32_MIN、量額缺值 NaN；含 2008 起點與閏日"),
        ("empty_0.kbr", empty, "n=0：只有 16 bytes 標頭"),
    ):
        data = kbr1.encode(cols)
        files[fname] = data
        n = len(cols["date"])
        cases.append({
            "file": fname,
            "valid": True,
            "note": note,
            "n": n,
            "padding": kbr1.padding_size(n),
            "byte_length": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "columns": cols,
        })
    bad = {
        "bad_magic.kbr": (b"KBR2" + files["basic_4.kbr"][4:], "magic", "標頭 magic 不是 KBR1"),
        "bad_scale.kbr": (files["basic_4.kbr"][:8] + (1000).to_bytes(4, "little") + files["basic_4.kbr"][12:],
                          "unsupported", "price_scale=1000"),
        "truncated.kbr": (files["basic_4.kbr"][:-8], "length", "少了最後 8 bytes"),
        "short_header.kbr": (b"KBR1\x00\x00", "length", "不足 16 bytes 標頭"),
    }
    for fname, (data, code, note) in bad.items():
        files[fname] = data
        cases.append({"file": fname, "valid": False, "note": note, "error": code})
    manifest = {
        "format": "KBR1",
        "spec": "contracts/README.md#kbr1、設計文件 §6.2",
        "missing": {"price": "INT32_MIN（-2147483648）→ null", "float": "NaN → null"},
        "cases": cases,
    }
    return files, manifest


def adjust_case() -> dict:
    """含現金股利與配股（參考價非整數比）兩個事件、事件之間一根停牌缺口的 10 根 K 棒。"""
    bars = {
        "date": ["2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-06-05",
                 "2026-06-08", "2026-06-10", "2026-06-11", "2026-06-12", "2026-06-15"],
        "open": [100.0, 101.0, 102.0, 99.0, 98.5, 99.0, 100.5, 90.0, 91.0, 92.0],
        "high": [101.5, 102.5, 103.0, 100.0, 99.5, 100.5, 101.0, 91.5, 92.5, 93.0],
        "low": [99.5, 100.5, 101.0, 98.0, 97.5, 98.5, 99.5, 89.0, 90.0, 91.0],
        "close": [101.0, 102.0, 102.5, 99.5, 99.0, 100.0, 100.0, 91.0, 92.0, 92.5],
    }
    events = [
        {"ex_date": "2026-06-04", "prev_close": 102.5, "ref_price": 99.5, "kind": "cash_dividend",
         "note": "現金股利 3 元：參考價 = 102.5 − 3"},
        {"ex_date": "2026-06-11", "prev_close": 100.0, "ref_price": 90.91, "kind": "stock_dividend",
         "note": "配股 1 元（每股配 0.1 股）：參考價 = 100 / 1.1 = 90.909… 依升降單位取 90.91"},
    ]
    anchors = [
        {"time": "2026-06-01", "price_raw": 101.0},
        {"time": "2026-06-09", "price_raw": 100.0},
        {"time": "2026-06-15", "price_raw": 92.5},
        {"time": "2026-07-01", "price_raw": 95.0},
    ]
    return {
        "case": "dividend_and_stock_dividend",
        "description": "前復權：最新價不變、歷史乘 Π r_e（ex_date > t）；向後復權：最早價不變、乘 Π 1/r_e（ex_date ≤ t）。"
                       "2026-06-09 為停牌日（無 K 棒），錨點仍可落在該日。",
        "bars": bars,
        "events": events,
        "expected": {
            "forward": adjust_ref.adjust_bars(bars, events, "forward"),
            "backward": adjust_ref.adjust_bars(bars, events, "backward"),
            "anchors_forward": [
                {**a, "display_price": adjust_ref.anchor_to_forward(a, events)} for a in anchors
            ],
        },
    }


def resample_case() -> dict:
    """跨 ISO 年週、月界落在週中、停牌整週、無成交列、週中除息、未走完的當週（量為暫值）。"""
    bars = {
        "date": ["2025-12-24", "2025-12-26", "2025-12-29", "2025-12-31", "2026-01-02", "2026-01-05",
                 "2026-01-07", "2026-01-09", "2026-01-19", "2026-01-20", "2026-01-26", "2026-01-30",
                 "2026-02-02", "2026-02-03"],
        "open": [50.0, 50.5, 51.0, 52.0, 53.0, 52.5, 50.0, 49.5, None, None, 48.0, None, 47.0, 47.5],
        "high": [51.0, 51.5, 52.5, 53.5, 54.0, 53.0, 50.8, 50.0, None, None, 48.8, None, 47.9, 48.2],
        "low": [49.5, 50.0, 50.6, 51.5, 52.2, 52.0, 49.2, 48.9, None, None, 47.1, None, 46.5, 47.0],
        "close": [50.5, 51.0, 52.0, 53.0, 52.4, 52.4, 49.4, 49.0, None, None, 47.3, None, 47.6, 48.0],
        "volume_shares": [1200000.0, 800500.0, 950000.0, 1100000.0, 700123.0, 650000.0, 2100000.0, 900000.0,
                          0.0, 0.0, 500000.0, 0.0, 400000.0, 350000.0],
        "turnover_twd": [60480000.0, 40745450.0, 48925000.0, 57750000.0, 37106519.0, 34125000.0, 105000000.0,
                         44550000.0, None, None, 23950000.0, 0.0, 18960000.0, 16730000.0],
    }
    events = [{"ex_date": "2026-01-07", "prev_close": 52.4, "ref_price": 49.9, "kind": "cash_dividend",
               "note": "現金股利 2.5 元，除息日在週中"}]
    provisional = "2026-02-03"
    adjusted = adjust_ref.adjust_bars(bars, events, "forward")
    forward = {**bars, **{c: adjusted[c] for c in resample_ref.PRICE}}
    return {
        "case": "weekly_monthly",
        "description": "週＝ISO 週、月＝曆月；date 為桶內最後交易日。2025-12-29～2026-01-02 跨年同週；"
                       "2026-01-19、20 整週無成交（價格 null）；2026-01-30 無成交但計入週界；"
                       "2026-01-07 除息在週中，前復權須先復權再重採樣；2026-02-03 的量為暫值。",
        "bars": bars,
        "events": events,
        "provisional_volume_date": provisional,
        "expected": {
            adjust: {interval: resample_ref.resample(src, interval, provisional) for interval in ("1w", "1mo")}
            for adjust, src in (("none", bars), ("forward", forward))
        },
    }


def _weekdays(first: str, count: int) -> list[str]:
    day, out = date.fromisoformat(first), []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def quotes_case() -> dict:
    """最後交易日行情：漲跌基準、均量視窗與各種缺值。"""

    def case(name, note, days, closes, volumes, events=(), provisional=None) -> dict:
        columns = {"date": days, "close": closes, "volume_shares": volumes}
        events = [{"kind": "cash_dividend", **e} for e in events]
        return {"name": name, "note": note, "columns": columns, "adjust_events": events,
                "provisional_volume_date": provisional, "expected": quotes_ref.quote(columns, events, provisional)}

    month = _weekdays("2026-11-02", 32)  # 2026-11-02～2026-12-15
    rising = [100.0 + i * 0.5 for i in range(32)]
    lots = [1_000_000.0 + i * 10_000 for i in range(32)]
    short = _weekdays("2026-12-14", 4)  # 12-14～12-17
    cases = [
        case("normal_up", "31 列以上：均量取當日之前 30 列，不含當日也不含最早一列", month, rising, lots),
        case("exactly_29_prior", "當日之前只有 29 列：均量為 null", month[2:], rising[2:], lots[2:]),
        case("volume_missing_in_window", "視窗內有一列缺成交量：均量為 null", month, rising,
             [None if i == 20 else v for i, v in enumerate(lots)]),
        case("ex_dividend", "除息日：原始價下跌但高於參考價，漲跌為正", short, [101.0, 100.0, 100.0, 96.0],
             [2e6, 2e6, 2e6, 3e6],
             [{"ex_date": "2026-12-17", "prev_close": 100.0, "ref_price": 95.0}]),
        case("ex_dividend_yesterday", "昨日除息、已公告但未到的事件都不影響今日基準", short, [101.0, 100.0, 96.0, 97.0],
             [2e6, 2e6, 3e6, 1e6],
             [{"ex_date": "2026-12-16", "prev_close": 100.0, "ref_price": 95.0},
              {"ex_date": "2026-12-28", "prev_close": 97.0, "ref_price": 90.0}]),
        case("resumed_after_halt", "停牌期間（沒有任何列）除權，復牌首日以參考價為基準",
             ["2026-11-30", "2026-12-01", "2026-12-17"], [50.0, 52.0, 27.5], [5e5, 6e5, 9e5],
             [{"ex_date": "2026-12-10", "prev_close": 52.0, "ref_price": 26.0, "kind": "stock_dividend"}]),
        case("resumed_after_no_trade_rows", "停牌期間有無成交列：往前找最後一個收盤", short, [30.0, None, None, 31.5],
             [4e5, 0.0, 0.0, 7e5]),
        case("no_trade_today", "當日無成交：收盤與漲跌為 null，量為 0，基準照列", short, [30.0, 30.5, 31.0, None],
             [4e5, 4e5, 4e5, 0.0]),
        case("first_listing_day", "首日上市：沒有前一日收盤，不猜承銷價", ["2026-12-17"], [88.8], [1.5e7]),
        case("provisional_volume", "量為暫值；平盤；當日缺成交量", short, [30.0, 30.5, 31.0, 31.0],
             [4e5, 4e5, 4e5, None], provisional="2026-12-17"),
        case("delisted", "下市股：日期是它自己的最後交易日", ["2022-08-01", "2022-08-02"], [1.23, 1.17], [8e5, 1200500.0]),
    ]
    return {"case": "daily_quotes", "description": "單一標的最後交易日的行情；後端 kstock.serving.quotes 與前端 quoteOf 共用。",
            "cases": cases}


def build_all() -> dict[str, bytes]:
    """全部樣本：{相對 contracts/fixtures 的路徑: 內容}。"""
    catalog = json.loads((CONTRACTS / "indicators.json").read_text(encoding="utf-8"))
    out: dict[str, bytes] = {}
    for name, desc, bars in (
        ("synthetic_120", "LCG 合成 120 根：漲停跳空、停牌缺口、跳空下跌、一字平盤", synthetic_bars()),
        ("flat_then_rise_30", "前 12 根平盤、之後嚴格上漲：RSI 50→100、RSV=50、布林寬度 0", flat_then_rise_bars()),
        ("short_5", "5 根千元價：長度不足時整段 null", short_bars()),
    ):
        out[f"indicators/{name}.json"] = _json_bytes(indicator_case(name, desc, bars, catalog))
    kbr_files, manifest = kbr_cases()
    for fname, data in kbr_files.items():
        out[f"kbr/{fname}"] = data
    out["kbr/manifest.json"] = _json_bytes(manifest)
    out["adjust/dividend_and_stock_dividend.json"] = _json_bytes(adjust_case())
    out["resample/weekly_monthly.json"] = _json_bytes(resample_case())
    out["quotes/daily_quotes.json"] = _json_bytes(quotes_case())
    for name, document in backtest_cases.build().items():
        out[f"backtest/{name}.json"] = _json_bytes(document)
    return out  # NaN 由 json.dumps(allow_nan=False) 擋下


def check(expected: dict[str, bytes]) -> list[str]:
    """與磁碟比對；回傳不一致清單（缺檔、內容不同、多出的檔）。"""
    problems = []
    for rel, data in expected.items():
        path = FIXTURES / rel
        if not path.exists():
            problems.append(f"缺少 {rel}")
        elif path.read_bytes() != data:
            problems.append(f"內容不同 {rel}")
    on_disk = {p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*") if p.is_file()}
    problems += [f"多出 {rel}（不由腳本產生）" for rel in sorted(on_disk - set(expected))]
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="只比對，不寫入")
    args = parser.parse_args(argv)
    expected = build_all()
    if args.check:
        problems = check(expected)
        for p in problems:
            sys.stderr.write(p + "\n")
        return 1 if problems else 0
    for rel, data in expected.items():
        path = FIXTURES / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    sys.stdout.write(f"已寫入 {len(expected)} 個樣本到 {FIXTURES}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
