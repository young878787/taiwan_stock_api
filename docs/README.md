# docs 索引

| 目錄 | 放什麼 | 內容 |
|---|---|---|
| [`design/`](design/) | 設計文件 | [總體架構](design/taiwan_stock_api_architecture_summary.md)、[資料層／研究層分層與宇宙治理](design/layering_and_universe_design.md)、[看盤／繪圖／回測 Web 終端目標架構](design/trading_terminal_architecture.md)（契約檔在 repo 根 [`contracts/`](../contracts/README.md)） |
| [`guides/`](guides/) | 現行規則與操作指南 | [共通硬邊界](guides/hard-boundaries.md)、[coding-style](guides/coding-style.md)、[testing](guides/testing.md)、[維運手冊（部署／備份／除錯）](guides/operations.md)、[qlab 安裝與部署](guides/qlab_setup.md)、[官方全市場回補](guides/backfill.md)、[每日台股新聞日報](guides/news-daily.md)（角色規範見[台股新聞日報編輯](guides/news-daily-role.md)） |
| [`rest-api/`](rest-api/) | REST API 作業支線（FastAPI + SQLite） | [分析與決策](rest-api/rest_api_assignment.md)、[AI 輔助開發紀錄](rest-api/ai_development.md)、`openapi.json`、`api_examples.json`（後兩者由程式產生） |
| [`plans/`](plans/) | 計畫書 | `active/` 進行中、`completed/` 已結案；規範見 [plans/README.md](plans/README.md) |
| [`decisions/`](decisions/) | ADR | 只記理由，索引見 [decisions/README.md](decisions/README.md) |
| [`flows/`](flows/) | 流程圖 | 規範見 [flows/README.md](flows/README.md) |
| `reference/` | 與本專案無關的外部參考資料 | **不入版控**（`.gitignore`） |

放置原則：新文件先看上表有沒有對應目錄；`openapi.json`、`api_examples.json` 的路徑寫死在 `src/kstock/pipeline/opendata.py`、`src/kstock/api/client.py`，搬動需同步改程式。
