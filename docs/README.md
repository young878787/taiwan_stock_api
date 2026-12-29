# docs 索引

| 目錄 | 放什麼 | 內容 |
|---|---|---|
| [`design/`](design/) | 設計文件 | [總體架構](design/taiwan_stock_api_architecture_summary.md)、[資料層／研究層分層與宇宙治理](design/layering_and_universe_design.md)、[看盤／繪圖／回測 Web 終端目標架構](design/trading_terminal_architecture.md)（契約檔在 repo 根 [`contracts/`](../contracts/README.md)） |
| [`guides/`](guides/) | 現行規則與操作指南 | [共通硬邊界](guides/hard-boundaries.md)、[coding-style](guides/coding-style.md)、[testing](guides/testing.md)、[併發與排程使用手冊](guides/concurrency.md)、[維運手冊（部署／備份／除錯）](guides/operations.md)、[qlab 安裝與部署](guides/qlab_setup.md)、[官方公開資料 API 指南](guides/api.md)、[官方全市場回補](guides/backfill.md)、[命令列回測 kbt 使用手冊](guides/backtest_cli.md) |
| [`plans/`](plans/) | 計畫書 | `active/` 進行中、`completed/` 已結案；規範見 [plans/README.md](plans/README.md) |
| [`decisions/`](decisions/) | ADR | 只記理由，索引見 [decisions/README.md](decisions/README.md) |
| [`flows/`](flows/) | 流程圖 | 規範見 [flows/README.md](flows/README.md) |
| `reference/` | 與本專案無關的外部參考資料 | **不入版控**（`.gitignore`） |

放置原則：新文件先看上表有沒有對應目錄。
