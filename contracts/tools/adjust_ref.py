"""復權參考實作（D3、D7；樣本見 contracts/fixtures/adjust/）。

正本只存原始價；除權息事件 e 帶 ex_date（除權息交易日）、prev_close（除權息前一交易日收盤）、
ref_price（除權息參考價，TWSE TWT49U／TPEx 公告值）。單一事件的調整比 r_e = ref_price / prev_close。

- 前復權（畫面切換用，最新價＝真實價）：adj_t = raw_t × Π_{e: ex_date_e > t} r_e
- 向後復權（回測報酬用，最早價＝真實價）：adj_t = raw_t × Π_{e: ex_date_e ≤ t} (1 / r_e)

開高低收同乘一個因子；成交量不調整（v1 不做股數還原）。
線條錨點（D7）存原始價：前復權顯示價 = price_raw × 前復權因子(錨點日期)，錨點日期不必是 K 棒日。
正式程式不得 import 本模組（rule: contract-tools-not-imported）。
"""

from __future__ import annotations

from datetime import date


def event_ratio(event: dict) -> float:
    """r_e = ref_price / prev_close；兩者皆須為正數。"""
    prev_close, ref = event["prev_close"], event["ref_price"]
    if prev_close <= 0 or ref <= 0:
        raise ValueError(f"除權息事件價格必須為正：{event!r}")
    return ref / prev_close


def _sorted_events(events: list[dict]) -> list[dict]:
    days = [e["ex_date"] for e in events]
    if len(set(days)) != len(days):
        raise ValueError("同一標的同一 ex_date 只能有一筆事件（合併現金與股票股利後的參考價）")
    return sorted(events, key=lambda e: e["ex_date"])


def forward_factor(day: str, events: list[dict]) -> float:
    """前復權因子：ex_date 在 day 之後的事件 r_e 連乘（依 ex_date 升冪相乘）。"""
    d = date.fromisoformat(day)
    factor = 1.0
    for e in _sorted_events(events):
        if date.fromisoformat(e["ex_date"]) > d:
            factor *= event_ratio(e)
    return factor


def backward_factor(day: str, events: list[dict]) -> float:
    """向後復權因子：ex_date 不晚於 day 的事件 1/r_e 連乘（依 ex_date 升冪相乘）。"""
    d = date.fromisoformat(day)
    factor = 1.0
    for e in _sorted_events(events):
        if date.fromisoformat(e["ex_date"]) <= d:
            factor *= 1.0 / event_ratio(e)
    return factor


def adjust_bars(bars: dict[str, list], events: list[dict], mode: str) -> dict[str, list]:
    """欄式 K 棒 → 復權後的開高低收與每根因子；mode 為 forward 或 backward。"""
    if mode not in ("forward", "backward"):
        raise ValueError(f"未知復權模式：{mode}")
    fn = forward_factor if mode == "forward" else backward_factor
    factors = [fn(d, events) for d in bars["date"]]
    out: dict[str, list] = {"factor": factors}
    for name in ("open", "high", "low", "close"):
        out[name] = [None if v is None else v * f for v, f in zip(bars[name], factors)]
    return out


def anchor_to_forward(point: dict, events: list[dict]) -> float:
    """線條錨點（原始價）→ 前復權畫面上的價格。"""
    return point["price_raw"] * forward_factor(point["time"], events)
