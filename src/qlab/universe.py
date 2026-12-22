"""研究層宇宙 spec：回測宇宙的單一可重現定義（WP2/WP5）。

核心命題：資料層只放資料，回測宇宙由研究層的 spec 定義且可重現。
此模組把原本散落三處的宇宙語意收斂到單一 :class:`UniverseSpec`：

- ``export-h5.slice_top_symbols``（export-tw100）＝ ``code_first_n`` 的切片實作；
- 回測 CLI ``--top-symbols N``（``qlab backtest`` / ``exec-timing``）＝
  CLI int 向後相容別名，解析成 ``UniverseSpec.code_first_n(n)``；
- RD-Agent ``--universe tw100`` ＝ ``UniverseSpec.code_first_n(100)`` 的別名
  （與回測口徑一致，見 :mod:`qlab.agent.rdagent_runner`）。

``market_cap``（回測 CLI ``--mcap-top-n N``）是建議口徑：逐時點市值前 N 名企業，
名單來自 ``kstock.universe.market_cap``（約每月一期快照）。``code_first_n``／tw100
為舊口徑，只保留供重現舊報告。

``pit_liquidity``（WP5）為逐日 point-in-time 資格矩陣：
每個再平衡日以「當時」的滾動流動性排名取前 N 檔 + 上市滿 N 日 + 下市自動退場，
同時治好幸存者偏差（下市股進入歷史橫截面）與宇宙前視（排名不用未來資訊）。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

if TYPE_CHECKING:
    import pandas as pd

# 標的鍵 {market}{symbol} 的市場別前綴
MARKET_PREFIX = r"^(?:TSE|OTC|EMG)"
# 名單快照約每月一期；沿用超過這麼多天代表快照有缺口
_STALE_SNAPSHOT_DAYS = 62


@dataclass(frozen=True)
class UniverseSpec:
    """回測宇宙的宣告式定義（可序列化、可重現）。

    - ``kind="all"``：資料集全部標的。
    - ``kind="code_first_n"``：instrument 代碼序（``sorted(instruments)[:n]``，
      OTC < TSE）取前 ``n`` 檔（tw100 即此）——**舊口徑**，只供重現舊報告。
    - ``kind="pit_liquidity"``：point-in-time 流動性過濾（見 :func:`pit_eligibility_mask`）。
    - ``kind="market_cap"``：逐時點市值前 ``n`` 名（見 :func:`market_cap_eligibility_mask`）。
    """

    kind: str  # "all" | "code_first_n" | "pit_liquidity" | "market_cap"
    n: int | None = None
    lookback_days: int = 60
    min_listed_days: int = 120

    @staticmethod
    def all() -> "UniverseSpec":
        """資料集全部標的。"""
        return UniverseSpec(kind="all")

    @staticmethod
    def code_first_n(n: int) -> "UniverseSpec":
        """instrument 代碼序前 ``n`` 檔（舊口徑，供重現舊報告）。"""
        return UniverseSpec(kind="code_first_n", n=n)

    @staticmethod
    def pit_liquidity(
        top_n: int, lookback_days: int = 60, min_listed_days: int = 120
    ) -> "UniverseSpec":
        """PIT 流動性過濾（近 ``lookback_days`` 日均成交金額前 ``top_n`` 檔、上市滿 ``min_listed_days`` 日）。

        資格逐日判定（見 :func:`pit_eligibility_mask`）：下市股序列結束自動退場，
        新上市股滿 ``min_listed_days`` 個有價交易日才入宇宙。
        """
        return UniverseSpec(
            kind="pit_liquidity", n=top_n, lookback_days=lookback_days, min_listed_days=min_listed_days
        )

    @staticmethod
    def market_cap(top_n: int = 100) -> "UniverseSpec":
        """逐時點市值前 ``top_n`` 名：每個日期用嚴格早於它的最近一期快照。"""
        return UniverseSpec(kind="market_cap", n=top_n)

    def describe(self) -> str:
        """繁體中文可重現描述，供回測報告 params 記錄宇宙定義。"""
        if self.kind == "all":
            return "all（資料集全部標的）"
        if self.kind == "code_first_n":
            return f"code_first_n(n={self.n})（代碼序前 {self.n} 檔）"
        if self.kind == "pit_liquidity":
            return (
                f"pit_liquidity(top_n={self.n}, lookback_days={self.lookback_days}, "
                f"min_listed_days={self.min_listed_days})"
            )
        if self.kind == "market_cap":
            return (
                f"market_cap(top_n={self.n})（市值前 {self.n} 名；逐日用嚴格早於當日的最近一期快照，"
                "停牌／下市當日退場）"
            )
        raise ValueError(f"未知的宇宙 kind：{self.kind}")

    def slice_instruments(self, instruments: list[str]) -> list[str]:
        """對資料集標的清單套用宇宙切片，回傳最終回測宇宙。

        ``pit_liquidity``／``market_cap`` 不支援靜態切片（需逐日 eligible mask，見
        :func:`pit_eligibility_mask`、:func:`market_cap_eligibility_mask`）。
        """
        if self.kind == "all":
            return list(instruments)
        if self.kind == "code_first_n":
            return sorted(instruments)[: self.n]
        if self.kind == "market_cap":
            raise NotImplementedError("market_cap 是逐日名單，請用 market_cap_eligibility_mask（eligibility 矩陣）")
        raise NotImplementedError(
            "pit_liquidity 的切片尚未支援：PIT 橫截面過濾為逐日資格矩陣"
            "（用 qlab.universe.pit_eligibility_mask），靜態切片語意不適用"
        )


def _tradable(price_df: "pd.DataFrame") -> tuple["pd.DataFrame", "pd.DataFrame", "pd.DataFrame"]:
    """(收盤 wide, 量 wide, 當日可交易矩陣)；停牌 0 值與下市後缺值皆不可交易。"""
    close = price_df["$close"].unstack("instrument")
    vol = price_df["$volume"].unstack("instrument")
    return close, vol, (close > 0) & (vol > 0)


def pit_eligibility_mask(
    price_df: "pd.DataFrame",
    top_n: int,
    lookback_days: int = 60,
    min_listed_days: int = 120,
) -> tuple["pd.DataFrame", "pd.Series"]:
    """point-in-time 流動性資格矩陣（WP5 / 階段 C3）。

    以「當時可得」的資料逐日判定資格，無前視：

    - 流動性：``min(lookback_days, ...)`` 日的滾動平均成交金額（proxy = close × volume；
      h5 內無 turnover 欄位，兩者排名等價——比例同尺度）橫截面排名前 ``top_n``。
    - 上市天數：累積有價資料日 ≥ ``min_listed_days``（新上市股先出場後才入宇宙）。
    - 下市：序列結束（close/volume 缺值）→ 成交金額 proxy 為 NaN → 自動退場。

    回傳 ``(eligible_mask, universe_size)``：mask 對齊 ``price_df`` 的日期×標的
    （值=bool）；universe_size 為逐日合格檔數序列。

    ``price_df``：daily_pv.h5 格式（MultiIndex (datetime, instrument)、欄位 $close/$volume）。
    """
    close, vol, tradable = _tradable(price_df)
    # 停牌 0 收盤/0 量 → NaN（不計入流動性與資料日數）
    amt = (close * vol).where(tradable)
    amt_mean = amt.rolling(lookback_days, min_periods=1).mean()
    rank = amt_mean.rank(axis=1, ascending=False, na_option="keep")
    liquidity_ok = rank <= top_n
    listed_ok = tradable.cumsum() >= min_listed_days
    # 當日可交易（下市/停牌當日即退場；否則滾動均值會殘留 lookback_days 日）
    eligible = (liquidity_ok & listed_ok & tradable).reindex(close.index).fillna(False)
    eligible = eligible.astype(bool)
    universe_size = eligible.sum(axis=1)
    return eligible, universe_size


def symbol_of(instrument: str) -> str:
    """標的鍵 ``{market}{symbol}`` → 代碼。名單一律以代碼對應，不看當時或現在的市場別。"""
    return re.sub(MARKET_PREFIX, "", instrument)


def legacy_universe_warning(instruments: Iterable[str]) -> str | None:
    """代碼序宇宙（code_first_n／tw100）遇到含上櫃標的的資料集時的警告文字。"""
    if not any(str(i).startswith("OTC") for i in instruments):
        return None
    return (
        "資料集含上櫃（OTC）標的：代碼序 OTC 排在 TSE 之前，code_first_n／tw100 的名單已非原 tw100"
        "（只供重現舊報告；新研究請用 --mcap-top-n／export-mcap100）"
    )


def load_membership(start: date, end: date, top_n: int) -> pl.DataFrame:
    """讀市值名單：涵蓋 [start, end] 每一天需要的快照（含 start 之前最近的一期）。"""
    from kstock.config.settings import settings as kstock_settings
    from kstock.storage.parquet import ParquetStore
    from kstock.universe.market_cap import membership

    # 起日當天要用「嚴格早於」它的快照，所以往前一天查
    store = ParquetStore(settings_=kstock_settings)
    members = membership(store, start - timedelta(days=1), end, top_n=top_n)
    if members.is_empty():
        raise ValueError(f"{start} ～ {end} 沒有任何市值快照（top_n={top_n}）；請先回補市值名單所需資料")
    return members


def read_membership_csv(path: Path) -> pl.DataFrame:
    """讀 ``export-mcap100`` 寫出的 membership.csv（代碼保留前導零）。"""
    return pl.read_csv(path, schema_overrides={"symbol": pl.Utf8, "snapshot_date": pl.Date})


def _snapshot_positions(members: pl.DataFrame, dates) -> tuple[np.ndarray, np.ndarray]:
    """(快照日序列, 各日期採用的快照索引)；嚴格早於該日的最近一期，-1＝還沒有快照。

    快照日的發行股數盤後才公布，所以當日不能用當日的快照。
    """
    snapshots = members["snapshot_date"].unique().sort().to_numpy().astype("datetime64[D]")
    days = np.asarray(dates, dtype="datetime64[D]")
    return snapshots, np.searchsorted(snapshots, days, side="left") - 1


def effective_members(members: pl.DataFrame, dates) -> pl.DataFrame:
    """只留「期間內至少有一天用得到」的快照列。"""
    snapshots, positions = _snapshot_positions(members, dates)
    used = snapshots[np.unique(positions[positions >= 0])]
    if not used.size:
        return members.clear()
    return members.filter(pl.col("snapshot_date").is_in(used.astype("O").tolist()))


def market_cap_eligibility_mask(
    price_df: "pd.DataFrame", members: pl.DataFrame
) -> tuple["pd.DataFrame", "pd.Series"]:
    """逐時點市值名單的資格矩陣；形狀與 :func:`pit_eligibility_mask` 相同。

    日期 t 的名單＝``snapshot_date < t`` 的最近一期；第一期之前沒有資格。
    停牌／下市當日退場（與 PIT 流動性宇宙同一條可交易規則）。
    ``members`` 欄位至少有 ``snapshot_date``、``symbol``。
    """
    close, _vol, tradable = _tradable(price_df)
    snapshots, positions = _snapshot_positions(members, close.index.values)
    symbols = [symbol_of(c) for c in close.columns]
    # 最後一列全 False：positions == -1（還沒有快照）取到它
    table = np.zeros((len(snapshots) + 1, len(symbols)), dtype=bool)
    for row, snapshot in enumerate(snapshots.astype("O")):
        chosen = set(members.filter(pl.col("snapshot_date") == snapshot)["symbol"])
        table[row] = [symbol in chosen for symbol in symbols]
    eligible = tradable & table[positions]
    return eligible, eligible.sum(axis=1)


def market_cap_coverage(price_df: "pd.DataFrame", members: pl.DataFrame) -> str:
    """報告用：快照範圍，以及名單套到這份價格資料時的缺口。"""
    dates = price_df.index.get_level_values("datetime").unique().sort_values().values
    used = effective_members(members, dates)
    if used.is_empty():
        raise ValueError("價格資料期間內沒有任何可用的市值快照（需早於交易日）")
    notes = [
        f"市值快照 {used['snapshot_date'].n_unique()} 期"
        f"（{used['snapshot_date'].min()} ～ {used['snapshot_date'].max()}）"
    ]
    priced = {symbol_of(i) for i in price_df.index.get_level_values("instrument").unique()}
    if missing := sorted(set(used["symbol"]) - priced):
        notes.append(
            f"⚠️ 快照成分缺價格資料 {len(missing)} 檔（買不到它們，仍有倖存者偏差）："
            + "、".join(missing[:10])
            + ("…" if len(missing) > 10 else "")
        )
    snapshots, positions = _snapshot_positions(members, dates)
    if before := int((positions < 0).sum()):
        notes.append(f"第一期快照前 {before} 個交易日無持股（仍計入年化與基準比較）")
    covered = positions >= 0
    stale = (dates[covered].astype("datetime64[D]") - snapshots[positions[covered]]).astype(int)
    if stale.size and stale.max() > _STALE_SNAPSHOT_DAYS:
        notes.append(f"⚠️ 快照有缺口：最久沿用了 {int(stale.max())} 天前的名單")
    return "；".join(notes)
