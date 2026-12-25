# 0005 共通硬邊界（多 agent 實作前的固定檢查）

- 狀態：採用（第 1 條由 [0013](0013-concurrency-boundaries.md)、[0014](0014-single-release-postgres.md)、[0016](0016-backtest-v2.md) 補充）
- 日期：2026-12-21
- 來源：使用者 2026-12-21 要求「先立共通硬邊界（lint、ast-grep 等固定檢查）」；架構依據 [ADR 0004](0004-trading-terminal-architecture.md)

## 背景

ADR 0004 定案後，接下來由多個 agent 平行實作 17 個工作包。各 agent 互不知道彼此的上下文，AGENTS.md 與設計文件裡的不變量若只靠文字，很容易被局部最佳化繞過，例如在業務模組直接 `write_parquet`、用 `print` 除錯後留下、用 `date.today()` 算交易日。

2026-12-21 盤點：既有機器檢查只有工具箱通用的 ruff、3 條 ast-grep 規則與行數／檔數上限；「Polars 不用 pandas」「DuckDB 不落檔」「測試離線」等專案不變量都只有文字。以本 ADR 的規則掃描既有程式為 0 違規，因此可以直接設為硬邊界，不需要例外清單。

## 決定

1. **專案硬邊界以 ast-grep 規則實作**（HB-01～HB-11，清單與範圍見 `docs/guides/hard-boundaries.md`）。理由：個人 lint 與 CI 已經在跑 repo 的 `ast-grep test`／`scan`，加規則不需新增工具或依賴；每條規則都附 `rule-tests` 的合規與違規案例。
2. **ADR 0004 的新模組先立規則、後建程式**：服務層（`daemon`、`ingest`、`serving`、`server`、`obs`、`indicators`、`userstate`）的禁 `print`、台北時區、分層依賴規則現在就生效。第一行程式就受約束，不用事後清理。
3. **依賴方向用 ast-grep 的 import 規則守**（HB-08～HB-10），不引入 import-linter。理由：目前只需要 3 條方向限制，ast-grep 已足夠；超過這個規模再評估改用 import-linter。
4. **測試禁連網改為機制**（HB-12）：`tests/conftest.py` 以 autouse fixture 攔截 `socket.connect`／`connect_ex`／`getaddrinfo`，非本機目標一律失敗。理由：原本「測試全部離線」只是約定，mock 漏一處就會在測試裡真的打 API，被限流時會出現不穩定的失敗。
5. **文件一致性測試**（HB-13）：落實 ADR README「目前尚無文件一致性測試」所留的缺口。另外要求每條專案規則都必須登錄在硬邊界表，避免出現沒有理由、沒有文件的規則。
6. **規則範圍刻意避開 qlab 的既有例外**：pandas、`to_parquet` 快取、`except: pass` 只限 `src/kstock`，不追溯 qlab（qlab 用 pandas 是 AGENTS 明文的例外）。

## 後果

- ADR 0004 後果段「禁止 print 的 ast-grep 規則由 WP-J 補上」已由本 ADR 提前落地。
- 規則以路徑判斷「服務層」：新增服務層模組時，必須同步把它加進 `service-no-print`、`service-taipei-clock` 的 `files`，以及 `top-layer-import-direction`／`obs-no-business-import` 的正則，同時更新硬邊界表。
- HB-12 會讓任何仍嘗試連網的測試失敗（導入時 0 個）；之後若需要本機整合測試（例如 uvicorn 起在 127.0.0.1），本機回環不受限。
- CI 目前只跑 lint、不跑 pytest，因此 HB-12、HB-13 只在本機 L2 生效；把 pytest 加進 CI 另案處理。
- 前端尚無 lint，前端邊界列在硬邊界表第三節，由 WP-F1 提案。
