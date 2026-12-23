"""週／月 K 重採樣參考實作（計畫 P5；樣本見 contracts/fixtures/resample/）。

輸入為依日期嚴格遞增的日K（欄式）。規則：

- 分桶：週＝同一 ISO 週（週一起算，跨年依 ISO 年週，例如 2025-12-29 與 2026-01-02 同桶）；月＝同一曆月。
- 開＝第一根開、高＝最高、低＝最低、收＝最後一根收；成交量與成交金額加總。
- 無成交列（開高低收任一為 null）不參與價格，量額照樣加總；整桶都無成交時價格四欄皆為 null。
- 量額缺值（null）以 0 計入加總；整桶都缺時為 null。
- 桶的 date＝桶內最後一個交易日（含無成交列），first_date＝桶內第一個交易日。
  未走完的當週／當月照樣輸出，date 會隨新交易日往後移。
- 復權：先把日K復權再重採樣（不可先重採樣再乘因子，除息落在桶中間時高低點會錯）。
- 暫值：provisional_volume_date 落在桶內時，該桶 provisional=true（量照樣加總並標示）。

正式程式不得 import 本模組（rule: contract-tools-not-imported）。
"""

from __future__ import annotations

from datetime import date

PRICE = ("open", "high", "low", "close")
SUMS = ("volume_shares", "turnover_twd")


def bucket_key(day: str, interval: str) -> tuple[int, int]:
    """1w → (ISO 年, ISO 週)；1mo → (年, 月)。"""
    d = date.fromisoformat(day)
    if interval == "1w":
        iso = d.isocalendar()
        return (iso.year, iso.week)
    if interval == "1mo":
        return (d.year, d.month)
    raise ValueError(f"未知週期：{interval}")


def _sum(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def resample(bars: dict[str, list], interval: str, provisional_volume_date: str | None = None) -> dict[str, list]:
    """日K（欄式）→ 週／月 K（欄式，另含 first_date 與 provisional）。"""
    days = bars["date"]
    if any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("日期必須嚴格遞增")
    groups: dict[tuple[int, int], list[int]] = {}
    for i, day in enumerate(days):
        groups.setdefault(bucket_key(day, interval), []).append(i)
    out: dict[str, list] = {k: [] for k in ("date", "first_date", *PRICE, *SUMS, "provisional")}
    for idx in groups.values():
        traded = [i for i in idx if all(bars[c][i] is not None for c in PRICE)]
        out["date"].append(days[idx[-1]])
        out["first_date"].append(days[idx[0]])
        out["open"].append(bars["open"][traded[0]] if traded else None)
        out["high"].append(max(bars["high"][i] for i in traded) if traded else None)
        out["low"].append(min(bars["low"][i] for i in traded) if traded else None)
        out["close"].append(bars["close"][traded[-1]] if traded else None)
        for c in SUMS:
            out[c].append(_sum([bars[c][i] for i in idx]))
        out["provisional"].append(provisional_volume_date in {days[i] for i in idx})
    return out
