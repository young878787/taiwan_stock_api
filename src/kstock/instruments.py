"""instrument 參考表入庫：證交所 ISIN 一覽表（上市、上櫃、興櫃）→ normalized/instrument。

低頻參考表：每週日由 `weekly_refresh` 更新，也可手動執行（要拿得到資料庫；先停 collector）：

    uv run python -m kstock.instruments

行為：
- 三個市場各一頁，**都抓到、都通過檢查才寫入**，不寫半套；任一市場少於近期列數的 95% 就拒收。
- 以 write_reference_table 單檔 upsert（冪等鍵 symbol），重跑即更新；清單上消失的代碼（下市股）保留舊列。
- 輸出列數與庫內 market 分布（TSE/OTC/EMG）。
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

import polars as pl

from kstock.adapters import isin
from kstock.adapters.official import OfficialClient
from kstock.obs import QualityGateFailed, now_taipei
from kstock.storage.market import MarketStore

MIN_RATIO = 0.95
_RECENT = timedelta(days=14)  # 比這更早的快照日是已消失的代碼，不算進基準


def _recent_counts(store: MarketStore) -> dict[str, int]:
    """各市場在庫內最近一次更新時的列數；沒有舊表 → 空。"""
    if not store.normalized_files("instrument"):
        return {}
    old = store.read_normalized("instrument")
    recent = old.filter(pl.col("snapshot_date") > pl.col("snapshot_date").max() - _RECENT)
    return dict(recent.group_by("market").len().iter_rows())


def run_instruments(client: OfficialClient, store: MarketStore, today: date) -> int:
    """抓三個市場的清單並單檔 upsert 入庫；回傳本次列數。任何一頁不過就拋例外，舊表不動。"""
    baseline = _recent_counts(store)
    frames = []
    for market, mode in isin.MODES.items():
        raw = client.get("twse", f"isin-{market}", isin.URL, {"strMode": mode})
        frame = isin.parse(raw.body, market, today)
        if frame.height < baseline.get(market, 0) * MIN_RATIO:
            raise QualityGateFailed(
                f"ISIN 一覽表 {market} 只有 {frame.height} 檔，低於近期 {baseline[market]} 檔的 {MIN_RATIO} 倍"
            )
        frames.append(frame)
    # 轉市場當天可能同時出現在兩頁：以上市 > 上櫃 > 興櫃為準
    merged = pl.concat(frames).unique("symbol", keep="first", maintain_order=True)
    store.write_reference_table("instrument", merged, subset=["symbol"])
    return merged.height


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kstock.instruments",
        description="證交所 ISIN 一覽表 → instrument 參考表入庫（單檔 upsert，冪等鍵 symbol）",
    )
    parser.parse_args(argv)
    store = MarketStore()
    try:
        n = run_instruments(OfficialClient(), store, now_taipei().date())
    except Exception as e:  # CLI 邊界：任何失敗都以一行訊息與非 0 結束
        print(f"instrument 入庫失敗：{e}", file=sys.stderr)
        return 1
    print(f"instrument 入庫完成：本次抓取 {n} 列")
    df = store.read_normalized("instrument")
    print(f"庫內合計 {df.height} 檔，market 分布：")
    dist = df.group_by("market").len().sort("market")
    for market, count in dist.iter_rows():
        print(f"  {market}: {count} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
