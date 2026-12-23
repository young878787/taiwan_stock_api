"""盤中即時行情（在 API 程序內執行）：輪詢 → 組 15 分K → SSE；快照留檔供重啟接續與收盤入庫。

只供看盤。盤中不寫正本；收盤後由 collector 的 `intraday_bars` 工作（`settle`）核對官方日K 再入庫。
"""
