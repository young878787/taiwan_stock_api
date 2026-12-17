# 0002 docs 根層文件歸類

- 狀態：採用（修改 [0001](0001-docs-structure.md) 後果段「根層文件原地不動」）
- 日期：2026-12-17
- 來源：使用者 2026-12-17 要求整理歸類 `docs/` 內檔案

## 背景

[0001](0001-docs-structure.md) 為避免斷鏈，讓 7 份文件留在 `docs/` 根層，並註明「待引用處一併調整時再搬」。根層因此混放設計文件、操作指南、REST API 作業產物。

## 決定

1. **分類**：
   - `docs/design/`：`taiwan_stock_api_architecture_summary.md`、`layering_and_universe_design.md`（設計文件；後者階段 C 未完成，仍留在設計層，不另開計畫書）。
   - `docs/guides/`：`qlab_setup.md`（安裝與部署指南，與 coding-style／testing 同屬操作層）。
   - `docs/rest-api/`：`rest_api_assignment.md`、`ai_development.md`、`openapi.json`、`api_examples.json`（REST API 作業支線的文件與產出物）。
2. **同步引用**：`README.md`、`AGENTS.md`、`ARCHITECTURE.md`、兩份設計文件內的路徑，以及 `opendata.py` 的 `OPENAPI_PATH`、`client.py` 的 `api_examples.json` 輸出路徑。
3. **新增 `docs/README.md`** 作為目錄索引與放置原則。
4. `docs/reference/` 維持不入版控、檔案不動。

## 後果

- ADR 0001 內文提到的舊路徑是當時事實，不改；以本 ADR 為準。
- 目錄名 `design/`、`rest-api/` 是本專案自訂，不在工具箱範本內。
