# 實作守則

現行規則以此為準（[ADR 0001](../decisions/0001-docs-structure.md)）。

專案不變量（Polars 而非 pandas、Normalized Schema、成交量一律為股、型別慣例、儲存版式、qlab 評估規則）的完整條文在根目錄 `AGENTS.md`，本檔不重複，避免兩處分歧。

機器強制的規則（lint、ast-grep、禁連網、文件一致性）見 [hard-boundaries.md](hard-boundaries.md)；新增服務層模組時記得同步規則的 `files` 範圍（ADR 0005 後果段）。

## 常見修改

- **新增資料表／欄位**：同步改 `src/kstock/models/schema.py` 的 `TABLES` 與 `TABLE_DTYPES`，並把表名加進 `DuckStore.register_views` 的預設 tuple。
- **新增資料來源**：寫成 Adapter，輸出必須符合 Normalized Schema；張→股（×1000）只發生在 Adapter 層。
- **無 `date` 的參考表**：用 `ParquetStore.write_reference_table(table, df, subset)`，不走 `(symbol, date)` 寫入。
- **新增回測／因子分析**：成本一律以含成本（淨）績效判斷，報酬以復權價計；宇宙語意用 `qlab/universe.py` 的 `UniverseSpec`。

## 不要碰

- `data/`、`uv.lock`、`*.parquet`、`*.duckdb`、`.env` 不入版控。
- 正式研究宇宙是市值前 100 名企業（逐時點，ADR 0009）；tw100（代碼前 100 檔）只用來重現舊報告，語意勿改。
- `data/universe/*.txt|csv` 是採集範圍 manifest，不是回測宇宙。
- 既有程式的 lint 違規基準見 [testing.md](testing.md)；不得為了過關放寬 lint 設定或規則。
