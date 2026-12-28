# 併發與排程使用手冊

要寫背景工作、批次抓取、輪詢、佇列或前端非同步時，先查第 1 節，照該列做即可。會被機器擋下的寫法在第 2 節，理由見 [ADR 0013](../decisions/0013-concurrency-boundaries.md)。

**預設寫同步函式。** 本專案的 async 只有兩處：daemon 的主迴圈，以及 API 的 SSE 與 middleware。Polars、psycopg、檔案鎖都是同步的，由執行緒去跑。

## 1. 我要做什麼 → 最短做法

### 後端

| 我要… | 最短做法 | 照著抄 |
|---|---|---|
| 新增定時或盤後工作 | 寫同步函式 `job(ctx: JobContext) -> JobResult`，在 `contracts/jobs.json` 登錄時間、重試、逾時與連鎖，再到 `daemon/registry.py` 註冊。不自己排程、不自己拿鎖 | `src/kstock/ingest/daily_prices.py` |
| 打官方端點 | 用 `ctx` 提供的 `OfficialClient`，**逐筆依序**打。間隔由它控制，重試由 daemon 決定 | `src/kstock/adapters/official.py` |
| 新增 API 路由 | 寫 `def`，不寫 `async def`；FastAPI 會放到執行緒池 | `src/kstock/server/routers/` |
| API 收到、要跑很久的計算 | 寫進資料庫的佇列（限制每人件數），立刻回 job id；由獨立服務認領執行，前端輪詢 | `src/kstock/userstate/backtests/runs.py` 的 `UserRuns.submit`、`RunQueue.claim` |
| 本機大量讀寫檔案 | `with ThreadPoolExecutor(max_workers=N)`，逐一取 `future.result()` 並隔離單筆失敗 | `src/kstock/serving/build.py` |
| 吃滿 CPU 又可能卡死的計算 | 放在自己的常駐程序：一條工作執行緒計算，主執行緒每秒回報進度、處理取消與逾時；停不下來就結束程序，由 systemd 重啟 | `src/kstock/backtest/worker/service.py` 的 `Worker` |
| 一件計算裡有很多組互不相依的模擬 | `with ThreadPoolExecutor(max_workers=N)`；計算在會釋放 GIL 的編譯核心裡，只預排執行緒數兩倍的組數，依序收結果，結果才與執行緒數無關 | `src/kstock/backtest/optimize/search.py` 的 `run_all` |
| 同時到達的相同計算只做一次 | `InFlight.run`，完成或失敗即釋放；要留住結果的行情回應用 `ResponseCache` | `src/kstock/server/responses.py` |
| 常駐輪詢 | 一條 `daemon=True` 執行緒，以 `Event.wait(秒)` 等待，停機時 `set()` 就會醒 | `src/kstock/live/service.py` 的 `_run` |
| 從執行緒推給瀏覽器 | `EventHub.publish…`，內部走 `call_soon_threadsafe`；執行緒不得直接碰 `asyncio.Queue` | `src/kstock/server/routers/user/events.py` |
| 寫行情或 `data/serve` | 在 collector 鎖內寫，行情一律經 `MarketStore`；工作由 daemon 執行時已經持鎖 | `src/kstock/ingest/lock.py`、`src/kstock/storage/market.py` |
| 讀後寫同一筆資料庫資料 | 在 `Database.transaction()` 內先 `SELECT … FOR UPDATE` 鎖住那一列再改；序號用 sequence，不要「取最大值加一」 | `src/kstock/userstate/drawing_ops.py` |
| 一次讀多張表要互相一致 | `Database.transaction(snapshot=True)` | `src/kstock/userstate/drawing_ops.py` |

### 前端

| 我要… | 最短做法 | 照著抄 |
|---|---|---|
| 互不相依的多個請求 | `Promise.all`；允許部分失敗用 `Promise.allSettled` | `web/src/ui/watchlist/use_detail.ts` |
| 換標的或卸載時取消 | `AbortController`，在 cleanup 裡 `abort()` | 同上 |
| 定時更新 | `createPolling`：隱藏時暫停、回前景補讀、不重疊；cleanup 時 `stop()` | `web/src/ui/system/use_query.ts` |
| 兩個畫面同時要同一份資料 | `createShare().read(key, …)`，取消一個不影響另一個 | `web/src/data/loader.ts` |
| 等後端工作完成 | 可取消的輪詢，連續失敗有上限 | `web/src/backtest/job.ts` |
| 刻意不等結果 | `void f()`，而且 `f` 自己處理錯誤 | `web/src/ui/state/status.ts` 的 `start` |

## 2. 機器會擋的寫法

| 編號 | 擋什麼 | 改成 |
|---|---|---|
| HB-17 | `daemon`、`server` 以外出現 `async def` 或 `import asyncio` | 一般函式 |
| HB-18 | `create_task`、`ensure_future`、`gather`、`to_thread`、`run_in_executor` | 第 1 節對應的入口；非得在迴圈內並行時用 `asyncio.TaskGroup` |
| HB-19 | `async def` 的 API 路由 | `def` |
| HB-20 | `Thread` 沒寫 `daemon=True`、Executor 沒寫 `max_workers=`、`Queue()` 沒有上限 | 補上，並決定滿載時拒收還是斷線 |
| HB-21 | async 函式裡用阻塞的 HTTP、`time.sleep`、`subprocess`、`open`，或用 `sleep` 迴圈輪詢 | 移到同步函式；等待改用 `Event` |
| HB-22 | 前端沒人接的 Promise、把 async 函式當成一般回呼傳入 | `await`、`.catch()` 或 `void f()` |

另外兩條既有規則也相關：HTTP 只用 httpx（HB-11），`httpx.Client` 與 `subprocess` 必帶逾時。

只查這幾條時：

```bash
uvx --from ast-grep-cli@0.51.2 ast-grep scan && uvx ruff@0.17.5 check .
pnpm -C web lint      # 不在 CI，動到 web/ 時本機必跑
```

commit 前仍要跑[硬邊界全套](hard-boundaries.md)。

## 3. 機器擋不到，要自己看

- **間接阻塞**：async 函式呼叫同步函式、而後者又做 I/O，lint 看不出來。daemon 的 `step()` 就在事件迴圈上跑，只能做輕量的狀態判斷，重活要經 `start_thread`。
- **對外請求不要改成併發**：證交所會整批封鎖（HTTP 428），MIS 另有節流規則。這裡依序執行是刻意的，改快只會更快被擋。
- **執行緒脈絡**：自己開的執行緒不會帶到 `run_id`，要用 `contextvars.copy_context().run`；子程序則要傳 `current_context()` 過去重建（`src/kstock/obs/context.py`）。
- **PostgreSQL 交易**：每個交易占一條連線（API 上限 8 條），交易內不要打網路、不要算很久。
- **共享狀態**：兩條執行緒都會碰的欄位用 `threading.Lock` 保護，鎖內不做網路請求。
- **`queue.SimpleQueue` 沒有上限參數**，lint 不擋；使用時要在入口檢查容量。
- **前端迴圈裡的 `await`**：不設 lint。現有 8 處都必須依序，例如線條先送再讀。新寫的迴圈若各圈互不相依，改用 `Promise.all`。
- **時間相關的測試**：注入 `clock`、`sleep` 或 `waiter` 用假時鐘推進，不要真的等，也不要斷言實際耗時。

## 4. 交給 AI 時附上這段

```text
先讀 docs/guides/concurrency.md 第 1 節，指出這個需求對應哪一列，照該列的範例檔寫。
沒有對應的列就先停下來說明，不要自行引入新的併發寫法或套件。
多步驟流程先列表給我確認：步驟｜依賴誰的輸出｜依序或同時｜上限與逾時｜失敗時中斷或略過。
完成後跑硬邊界全套；不得用壓制註解過關。
```
