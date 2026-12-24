# 0013 併發與排程的硬邊界

- 狀態：採用（補充 [0005](0005-hard-boundaries.md) 第 1 條）
- 日期：2026-12-24
- 來源：使用者 2026-12-24 要求把通用的非同步指南改成本專案使用手冊，並以 lint 擋下錯誤用法

## 背景

- 原稿是通用指南，建議全面非同步，並引入 anyio、tenacity、Temporal 一類的套件。本專案相反：資料層是同步的，async 只出現在 daemon 主迴圈與 API 的 SSE、middleware。
- 2026-12-24 盤點 `src`：新增的 Python 規則只有 1 處命中，是 SSE 端點，本體不做 I/O。前端的 Promise 規則 1 處命中，已改寫。
- 同日試跑 `no-await-in-loop`：8 處命中，逐一看過都必須依序執行。

## 決定

1. **預設同步，async 只留在入口層**（HB-17、HB-19）。同步函式由執行緒執行，下層不必有兩套寫法。
2. **禁止裸背景任務**（HB-18）。`to_thread` 一併禁止，因為它的執行緒池在行程結束時會 join，卡住的工作會擋住停機。
3. **執行緒、池與佇列必須寫明上限與可停止**（HB-20）。
4. **能用現成規則就不自己寫**：async 內的阻塞呼叫用 Ruff 的 `ASYNC110`、`ASYNC2`（HB-21），前端用 typescript-eslint 的 `no-floating-promises`、`no-misused-promises`（HB-22）。
5. **不開 `no-await-in-loop`**：命中的全是刻意依序，開了只會累積例外註解。
6. **不引入新的併發套件**：現有的 daemon、`BacktestQueue`、`EventHub` 已涵蓋需求。

## 後果

- 規則只看語法，擋不到「async 函式呼叫同步函式、後者又做 I/O」；這類列在手冊第 3 節，靠審查。
- 新增需要 async 的入口模組時，要同時改 HB-17 的 `ignores` 與硬邊界表，並寫新 ADR。
- HB-22 在 `web/` 的 lint，不在 CI，只在本機生效。
- 前端 lint 開始讀型別資訊，執行時間會增加。
