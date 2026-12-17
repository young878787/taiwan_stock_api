# 0001 文件結構

- 狀態：採用（後果段「根層文件原地不動」已被 [0002](0002-docs-reorganize.md) 修改）
- 日期：2026-12-17
- 來源：個人工具箱範本 project-governance.md §1、§3、§4、§5

## 背景

導入前 `docs/` 只有 2 份文件入版控（`.gitignore` 的 `docs/*` 排除其餘），`AGENTS.md` 也在 `.gitignore` 內，設計文件、計畫與參考資料混放在同一層。導入時：

- 移除 `.gitignore` 的 `docs/*` 與 `AGENTS.md` 規則，讓文檔入版控；`docs/reference/`（與本專案無關的外部參考資料，含 11 MB PDF）維持不入版控。
- `docs/realtime_update_plan.md` 歸位為 `docs/plans/active/2026-12-17-realtime-update-plan.md`；`docs/ai.md`、`docs/anthropic_misuse_2026_09_zh_tw.md` 與 PDF 移到 `docs/reference/`。
- 已被 `README.md`／`AGENTS.md` 引用的 `docs/qlab_setup.md`、`docs/taiwan_stock_api_architecture_summary.md`、`docs/layering_and_universe_design.md` 原地不動，避免斷鏈。

## 決定

1. **文件結構與「哪裡為準」**：依範本 §1。現行規則集中在 `docs/guides/`、`AGENTS.md` 紅線與 lint；ADR 只記理由。
2. **計畫管理**：依範本 §3，見 `docs/plans/README.md`。
3. **ADR**：依範本 §4，見 `docs/decisions/README.md`。
4. **flows**：依範本 §5，見 `docs/flows/README.md`。

## 後果

- `AGENTS.md` 目前 104 行，超過範本建議的 80 行；內容未動，是否精簡由使用者決定。
- `docs/layering_and_universe_design.md`（階段 C 尚有未完成項）與 `docs/qlab_setup.md` 仍在 `docs/` 根層，尚未歸入 `plans/`、`guides/`；待引用處一併調整時再搬。
- `docs/flows/`、`docs/decisions/` 目前沒有實質內容，也尚未建立文件一致性測試（範本 §7）。
