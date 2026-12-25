# 收斂成單一正式版，狀態與行情改以 PostgreSQL 長期儲存並加入使用者帳號

狀態：**已結案（2026-12-25）**：步驟 1～8 完成並正式切換，決策見 [ADR 0014](../../decisions/0014-single-release-postgres.md)。**重開機後自動啟動、下一個交易日的排程與盤中報價，結案時還沒有機會驗證**（§9.5）；步驟 9 開放區網等使用者說要開再做。

使用者 2026-12-25 的要求：只留一個正式版（前後端）、不留回退版本；保持現有所有功能；用資料庫建立使用者（本機 PostgreSQL，含快取處理與移轉）。

## 0. 問題

現況為 2026-12-25 只讀盤點的結果：

| 項目 | 現況 |
|---|---|
| 沒有單一正式版 | `deploy/` 的設計是 Caddy＋系統層 systemd；實際跑的是使用者層 systemd 的 `kstock.server --dev`，前端是 Vite 5173。Caddy 沒裝，`web/dist` 沒有程式在送 |
| 兩種送檔、兩種認證 | 分塊由 Caddy 或 `--dev` 路由送；認證由 Caddy 帳密加 token，開發版則沒有認證 |
| 舊程式仍在 | v1（`src/kstock/api/`、`pipeline/opendata.py`、`storage/sqlite.py`）；它的 `data/kstock.sqlite3` 在這台機器不存在 |
| 狀態散在三個 SQLite | 見下表 |
| 單檔查詢每次掃檔 | `/bars`、`/chips` 每次請求掃 19 個年度 Parquet，34～53 ms；結果沒有伺服器端快取，回應也沒有壓縮 |
| 沒有使用者 | 所有資料表都沒有使用者欄位；瀏覽器端的快取、待送佇列、偏好也不分人 |
| 部分偏好只在瀏覽器 | 指標樣版與收藏、最近看過、自選清單顯示、線條預設、主題都只在 localStorage，換網址或換電腦就沒有 |

| 檔案 | 內容（列數） | 去向 |
|---|---|---|
| `data/app.sqlite3` | 自選 1、版面 1、線條 12（皆為 0050、都已是刪除紀錄）、回測 0；舊表 `drawings` 1 列，內容是空的 | PostgreSQL `app` |
| `data/run/ops.sqlite3` | 工作紀錄 18、告警 3、維運狀態 3 | PostgreSQL `ops` |
| `data/run/backfill.sqlite3` | 回補進度 28,836、設定 1 | PostgreSQL `ops` |

行情正本 `data/normalized/` 共 10 張表、約 2,292 萬列、264 MB，其中 `daily` 8,283,504、`margin` 7,408,084、`institutional` 6,723,345 列。

本機 PostgreSQL 16.16 已在 5432 執行。

## 1. 使用者決定（2026-12-25）

| # | 決定 | 計畫怎麼做 |
|---|---|---|
| 1 | 新建 `kstock` 資料庫，`.env` 放資料庫帳密 | 專用角色 `kstock`，以密碼連線（§2.2）。`.env` 已加上 `KSTOCK_DB_HOST`、`_PORT`、`_NAME`、`_USER`、`_PASSWORD`；**密碼是空的，由使用者填** |
| 2 | 現有行情存入 PostgreSQL 長期儲存，快取資料庫不動 | PostgreSQL 成為行情正本；`data/normalized/` 的 Parquet 與 `data/serve/` 的分塊維持原路徑、原格式，改當快取（§2.3） |
| 3 | 其他使用者要能看盤中即時行情，之後給家人內部使用 | 登入者都能看。只限家中成員、必須登入、不對外公開（§2.5） |
| 4 | 增強查詢與快取 | 單檔查詢改走資料庫索引、跨標的查詢、伺服器快取、回應壓縮（§2.6） |
| 5 | 舊 API（v1）收斂合併後刪除 | 查詢功能併入 v2，其餘刪除（§2.7） |
| 6 | 5173 的 agent-dock、舊 worktree（未另表示意見，照建議） | agent-dock 留作個人改程式工具，不算版本；切換後刪 `.claude/worktrees/` 的 21 個（4.1 GB）與已併入的 `wp/*` 分支。`young878787/feat-daily-stock-news` 有 4 個未併入提交，**不動** |

「快取資料庫不動」在此解讀為 Parquet、分塊與瀏覽器的行情快取都不換格式也不搬家。

## 2. 設計

### 2.1 唯一的正式版

| 項目 | 內容 |
|---|---|
| 入口 | `http://localhost:8010`，一個 API 程序同時送前端、K 線分塊與 API；**不需要 Caddy** |
| 送檔 | `routers/serve.py` 移到新套件 `server/static/` 並永遠啟用；另加前端送檔：`/assets/*` 長期快取、找不到就 404，其餘路徑回 `index.html` 且 `no-cache`。沿用現有的 `.br` 預壓檔判斷 |
| 啟動 | 只有 `python -m kstock.server`；刪除 `--dev` 與 `KSTOCK_API_TOKEN` |
| 服務管理 | 使用者層 systemd（現在就是這樣跑，已開 linger，開機會自動啟動）。`deploy/` 改成同一套範本，加一支 `deploy/install.sh`：建置前端、產生 `.br`、安裝 unit、重啟、檢查健康 |
| 區網 | 保留能力：`KSTOCK_TLS_CERT`／`KSTOCK_TLS_KEY`／`KSTOCK_ALLOWED_HOSTS`；綁非本機位址但沒有憑證時拒絕啟動 |
| 改前端 | 正式版只認 `web/dist`。`web/vite.config.ts` 保留（建置、測試、agent-dock 都要用），它的代理連到同一個 8010，要登入 |

取捨：使用者層 unit 會忽略 `ProtectSystem` 這類檔案沙箱，現在也是如此。要真正生效得改成系統層，本次不做。

### 2.2 資料庫

| 項目 | 內容 |
|---|---|
| 連線 | `127.0.0.1:5432`、資料庫 `kstock`、角色 `kstock`（非超級使用者），帳密讀 `.env`。密碼不進日誌、錯誤訊息與 `repr`；沒填密碼就拒絕啟動，並指出缺哪個鍵 |
| 套件 | 新增 `psycopg[binary,pool]`（3.3.x，同步介面，符合 HB-17）。不引入 ORM |
| 新套件 `src/kstock/db/` | 連線池（API 上限 8 條）、交易、結構遷移（`schema_version` 加編號 SQL 檔）。最底層：只依賴 psycopg 與 `kstock.config` |
| 逾時 | 連線 5 秒、等鎖 5 秒、一般查詢 10 秒；連線時區固定 `Asia/Taipei` |
| 資料庫停掉時 | 需要登入的請求回 503；collector 結束並由 systemd 每 10 秒重啟，恢復後照既有機制補跑；`ops status` 顯示「資料庫連不上」紅燈 |
| 不變的部分 | `collector.lock` 與單一寫入者規則；隔離批次、原始回應、`raw/mis/` 留檔仍是檔案 |

| schema | 資料表 | 說明 |
|---|---|---|
| `app` | `users` | `username`（不分大小寫唯一）、`password_hash`、`role`（`admin`／`member`）、`disabled_at`、時間欄 |
| `app` | `sessions` | 只存 token 的 SHA-256、`user_id`、建立／最後使用／到期時間 |
| `app` | `watchlists`、`layouts`、`drawing_items`、`drawing_revisions`、`backtest_runs` | 主鍵含 `user_id`；內容用 `jsonb` |
| `app` | `preferences` | `(user_id, key)` → `jsonb`，承接 localStorage 的偏好 |
| `ops` | `job_run`、`alert`、`daemon_state`、`rate_limit`、`rerun_request`、`backfill_unit`、`backfill_meta` | 欄位照舊，時間改 `timestamptz` |
| `market` | `daily`、`institutional`、`margin`、`issued_shares`、`adj_event`、`index_daily`、`calendar`、`instrument`、`hourly`、`bars_15m` | 欄位與鍵同 `models/schema.py`：價格 `double precision`、量 `bigint`；分K 時間用不帶時區的 `timestamp`，維持「台北時間」慣例 |
| `market` | `partition_state`、`release` | 每個「表 × 年」對應的 Parquet 雜湊；目前的 `data_version` |

由 SQLite 換過來時要逐項處理，否則會出錯：

- **寫入鎖**：SQLite 的 `BEGIN IMMEDIATE` 是整庫互斥，PostgreSQL 不是。線條改成先鎖 `(user_id, symbol)` 的版本列；`finish_seq`／`start_seq` 的「取最大值加一」改用 sequence；回測狀態轉移用 `SELECT … FOR UPDATE`。
- **一致快照**：讀線條的版本與內容用唯讀的 `REPEATABLE READ` 交易。
- **語法**：`?`、`LIMIT -1`、`lastrowid`、兩個參數的 `max()`、`INSERT OR REPLACE`、`sqlite_master` 都要改寫。
- **自動編號**：移轉後把 identity 調到最大 id 之後。

### 2.3 行情長期儲存

PostgreSQL 是正本，Parquet 是可以隨時由它重建的快取。讀 Parquet 的 qlab、回測、分塊建置、覆蓋率報告都不用改。

| 項目 | 內容 |
|---|---|
| 寫入入口 | 新增 `kstock.storage.market.MarketStore`；每日採集、分K 入庫、官方與 FinMind 回補、`instruments` 全部改走它。`ParquetStore` 只剩讀取與寫快取檔 |
| 寫入順序 | ① 用現有合併規則算出新增與更新列（來源優先序 HB-16 不變）→ ② 寫好 Parquet 暫存檔並算雜湊 → ③ 一個交易寫入資料列與該雜湊 → ④ 暫存檔換成正式檔 |
| 中途當機 | ③ 之前：兩邊都沒變。③ 與 ④ 之間：檔案雜湊與 `partition_state` 不符，collector 啟動與每次寫入前會發現，由 PostgreSQL 重建該檔 |
| 每週核對 | `weekly_refresh` 逐表逐年比對兩邊內容，不符就告警 |
| 手動重建 | `python -m kstock.ops rebuild-cache [--table T] [--year Y]` |
| 資料版本 | 算法不變，寫入後存進 `market.release`；瀏覽器現有的分塊快取不會失效 |
| 索引 | 主鍵 `(symbol, date)` 供單檔查詢，另加 `(date)` 供單日全市場查詢與按年匯出 |
| 備份 | `contracts/jobs.json` 新增每日工作：`pg_dump` 備份 `app`、`ops`，每週加備 `market`；保留 7 份與 4 份。備份與資料庫在同一顆硬碟，**硬碟壞掉會一起消失**，要另外指定外接或別台的路徑（`KSTOCK_BACKUP_DIR`） |

分K 仍然只供看盤，不得用於回測或因子（ADR 0012）。

2026-12-25 用三張大表全部資料的副本在拋棄式叢集實測（關閉 fsync，正式環境載入會較慢）：

| 表 | 載入＋建索引 | 資料＋索引大小 | 查單檔全部歷史 | 查單日全市場 |
|---|---|---|---|---|
| `daily` | 12.8＋6.8 秒 | 902＋321 MB | 4.3 ms | 2.6 ms |
| `institutional` | 8.4＋5.5 秒 | 681＋260 MB | 7.2 ms | 2.9 ms |
| `margin` | 9.8＋7.2 秒 | 749＋287 MB | 3.8 ms | 1.9 ms |

三張表最早與最近一年讀回後，與 Parquet 完全相等；匯出一年約 1 秒；`pg_dump` 三張表 10.5 秒、331 MB。磁碟剩餘 269 GB。

### 2.4 使用者與登入

| 項目 | 內容 |
|---|---|
| 建立帳號 | `python -m kstock.ops user add <名稱> [--admin]`，另有 `list`、`disable`、`passwd`；密碼互動輸入，不進指令列與日誌。**不開放自行註冊** |
| 密碼 | 標準庫 `hashlib.scrypt`，每人隨機 salt，參數一併存檔；同時最多算 2 個，避免吃光記憶體 |
| 登入狀態 | 隨機 256 位元 token 放 Cookie（`HttpOnly`、`SameSite=Strict`，HTTPS 時加 `Secure`）；30 天沒使用就到期；登出、停用、改密碼立即失效 |
| 防猜 | 同帳號 15 分鐘內錯 5 次回 429；帳號不存在與密碼錯誤的回應、耗時一致 |
| 跨站寫入 | 沿用現有的 `Origin`、`Host`、`Content-Type` 檢查 |
| 不必登入 | 只有登入 API、`index.html` 與 `/assets/*`。分塊、SSE、`/metrics` 都要登入 |
| 新端點 | `POST /api/v2/auth/login`、`/logout`、`/password`，`GET /api/v2/auth/me`，`GET／PUT /api/v2/user/preferences/{key}`；先改 `contracts/` 再產生 OpenAPI 與前端型別 |
| 權限 | 行情、籌碼、盤中報價、燈號：登入者都能看。自選、版面、線條、回測、偏好：只看得到自己的，別人的一律回 404。日誌、工作紀錄、告警明細、`/metrics`：限管理者 |
| SSE | `EventHub` 的訂閱者帶使用者：線條事件只送本人，報價送給所有登入者；登出或停用時立即斷線 |

程式位置受「每資料夾 ≤ 10 個程式檔」限制：`server/`、`web/src/data/`、`web/src/ui/state/` 都已滿，所以新增 `server/auth/`、`server/static/`、`web/src/data/account/`、`web/src/ui/account/`。

### 2.5 多人看盤中行情

| 項目 | 內容 |
|---|---|
| 對來源的請求 | 仍是一條輪詢、一份記憶體快照，分送給所有人。**使用者變多不會多打請求**；間隔、每日 4,000 次與 100 檔上限都不變 |
| 名單分配 | 所有人正在看的標的優先，再輪流從每個人的自選各取一檔，最後以市值補滿。避免一個人的長清單占滿額度 |
| 超過 100 檔 | 排不進去的標的顯示盤後資料，不顯示過期報價 |
| 連線 | 每個瀏覽器共用一條 SSE；跟不上的連線照現有規則斷開重連 |
| 使用範圍 | 改寫 ADR 0012 第 1 條的「單人自用」為「家中成員內部使用、須登入、不公開、不轉送外人」。MIS 條款禁止未經同意以自動程式下載，**擴大到家人不會降低這個風險**，由使用者判斷並承擔；`KSTOCK_LIVE_SOURCE=off` 可隨時關閉 |

家人用自己的手機或電腦看，需要開放區網，列為最後的獨立步驟（步驟 9）：

- 走 HTTPS。密碼不能在家用網路上明文傳送，瀏覽器的多分頁鎖也只在 HTTPS 或本機才有。用自建憑證，每台裝置要安裝一次信任。
- 只開 8010 給區網。PostgreSQL（5432）與 agent-dock（5173、8019）都不對家人開放；**5173 能在這台電腦執行任何指令，絕不能開到區網**。

### 2.6 查詢與快取

查詢：

| 項目 | 現況 | 改法 |
|---|---|---|
| 單檔日K、籌碼 | 每次掃 19 個檔，34～53 ms | 改查 PostgreSQL 主鍵索引（資料庫端 4～7 ms） |
| 市值排名 | 66 ms | 結果進伺服器快取 |
| 跨標的查詢 | 沒有 | 新增 `GET /api/v2/query/bars`、`/query/chips`：多檔 × 日期區間或單日全市場，可排序與篩選；用游標分頁，每頁最多 5,000 列；可下載 CSV。單句 10 秒逾時，每人同時最多 2 個 |

快取：

| 位置 | 現況 | 改法 |
|---|---|---|
| 伺服器記憶體 | 幾乎沒有 | 日K、籌碼、市值、報價的回應依「參數＋資料版本」快取，總量上限 128 MB、最久沒用的先丟；資料版本一換就失效；同一份資料多人同時要，只算一次 |
| 回應壓縮 | 沒有：代碼清單每次傳 428 KB | 大於 1 KB 的 JSON 以 gzip 傳送，壓縮後的內容一起快取；SSE 不壓縮。代碼清單壓縮後約 35 KB |
| K 線分塊（HTTP） | `public, immutable` | 改 `private, immutable`；檔名含內容雜湊，仍然不必重新驗證 |
| meta、代碼清單（ETag） | 以 ETag 重新驗證 | 不變 |
| 自選、版面、線條、登入回應 | `no-store` | 不變；新端點比照 |
| `index.html`／`assets` | 只有 Caddy 會設 | 改由 API 設，規則相同 |
| IndexedDB `kstock-data` | 行情快取，不分人 | 不動、維持共用：內容是盤後行情，沒有個人資料 |
| IndexedDB `kstock-outbox` | 線條待送佇列，**不分人** | 改為每位使用者一個。否則甲沒送完的線條，會在乙登入後送進乙的帳號 |
| localStorage 偏好 | 6 個鍵，不分人 | 指標樣版、指標收藏、最近看過、清單顯示、線條預設、主題與首次提示改存 `preferences`；本機留一份該使用者的副本供離線使用 |
| localStorage 位置與待送版面 | 不分人 | 留在本機，鍵加上使用者 id |
| 登入狀態 | 無 | 每個請求查一次資料庫，不快取，停用才會立即生效（實測查一次中位數 0.03 ms）。**不引入 Redis** |
| 多分頁 | 共用一條 SSE | 登出或換人時通知其他分頁回到登入畫面 |
| 離線 | 可看已快取的標的 | 保留：連不上伺服器（不是 401）時，用上次登入者的本機資料開啟 |

### 2.7 舊 API 的收斂

| v1 的功能 | 去向 |
|---|---|
| 日K 列表：代碼與日期篩選、分頁 | 併入 `GET /api/v2/query/bars` |
| 讀單筆日K | 併入 `GET /api/v2/bars/{symbol}?start=&end=` |
| 新增、修改、刪除日K | **不保留**。它們只改 v1 自己的 SQLite，從來不影響看盤資料；放進新版等於讓人手改官方行情，回測就無法重現 |
| 匯入 `datasets/twse_daily.json`、Python 用戶端 | 刪除；每日採集已涵蓋 |

### 2.8 刪除清單（不留回退版本）

| 類別 | 刪除 |
|---|---|
| 舊 API | `src/kstock/api/`、`pipeline/opendata.py`、`storage/sqlite.py`、`tests/api/`、`docs/rest-api/`、`datasets/twse_daily.json`、README 的 v1 章節 |
| 後端 | `--dev`、`KSTOCK_API_TOKEN`、`obs/opsdb.py`、`userstate/migrations.py`（SQLite v1、v2）、所有 `sqlite3` 用法 |
| 部署 | `deploy/Caddyfile`、`deploy/caddy.env.example`、系統層 unit 範本、維運手冊的「回退」段落 |
| 前端 | 給舊回測結果用的相容分支與範例（資料庫裡回測 0 筆，沒有舊結果要讀） |
| 移轉工具 | 切換驗收通過後一併刪除，只留在 git 歷史 |
| 資料檔 | 三個 SQLite 與 `-wal`／`-shm`：先移到 `data/backups/`；**驗收通過後由使用者確認再刪** |

程式不做雙寫到舊資料庫，也不留 SQLite 後備路徑。切換前的資料備份是防資料遺失，不是另一個版本。

不在範圍：下單、對外公開或 SaaS、多台機器、權限細分到個別功能、使用者管理畫面（先用 CLI）、跨標的查詢的專用畫面（先提供 API 與 CSV）。

## 3. 實作步驟

在獨立 worktree 做。**正式服務直接跑這個工作目錄的程式**，在原地改，下次重啟就會載入改到一半的版本。步驟 1～7 都不碰正式資料與服務。

| 步驟 | 內容 | 驗證 |
|---|---|---|
| 0 | 前置：使用者建立角色與資料庫、填 `.env` 密碼（§5） | 以 `.env` 的帳密連線成功 |
| 1 | `kstock.db`、結構遷移、測試用的拋棄式 PostgreSQL：每次測試執行起一個只走 Unix socket 的臨時叢集，每個測試用樣板複製一個資料庫。測試不讀 `.env` 的資料庫設定，碰不到正式的 5432 | `uv run pytest tests/db`；併發遷移只套用一次 |
| 2 | 行情：`MarketStore`、當機復原、每週核對、`rebuild-cache`、備份工作 | `uv run pytest tests/storage tests/ingest tests/pipeline tests/live` |
| 3 | `userstate` 改 PostgreSQL 並加 `user_id`；帳號、登入、權限、偏好；`EventHub`、回測佇列、`LiveService`、`backfill_intraday` 帶使用者 | `uv run pytest tests/userstate tests/server tests/backtest` |
| 4 | `runstore`、`alerts`、`backfill_state` 改用 `kstock.db`；刪 `obs/opsdb.py` | `uv run pytest tests/daemon tests/obs tests/ops` |
| 5 | 查詢與快取（§2.6）、單一入口（`server/static/`、刪 `--dev` 與 token、`deploy/install.sh`、新 unit） | `uv run pytest tests/server tests/deploy` |
| 6 | 前端：登入畫面、帳號選單、快取分人、偏好同步。`main.tsx` 的 `./ui/services` 與 `app.tsx` 的 `./rail/side_rail` 兩行 import 不動（agent-dock 掛在上面） | `pnpm -C web lint && pnpm -C web test && pnpm -C web build && pnpm -C web test:e2e` |
| 7 | 移轉工具，並用正式資料的**副本**在拋棄式叢集完整演練一次 | §4 的核對全部相符 |
| 8 | 正式切換（§5），驗收後刪除舊東西（§2.8）、同步文件、結案 | §6 |
| 9 | 開放區網給家人（§2.5）；**另外等使用者說要開再做** | §6.2 R7 |

## 4. 移轉與核對

移轉工具預設只核對不寫入，加 `--apply` 才寫；**每個 schema 各在一個交易內**，任何一項不符就整個 schema 不寫入。目標表不是空的就拒絕執行。

| 來源 | 目標 | 核對 |
|---|---|---|
| `data/normalized/` 10 張表 | `market` | **每張表、每一年**讀回後與 Parquet 逐列逐欄相等（含空值）；列數與 §0 相符 |
| `watchlists`、`layouts` | 加上管理者的 `user_id` | 逐筆 JSON 相等、順序相同 |
| `drawing_items`、`drawing_revisions` | 同上 | 逐列相等，**含已刪除的紀錄與版本號**（少了會讓其他分頁的增量同步漏掉刪除） |
| 舊表 `drawings` | 不搬 | 內容不是空的就中止 |
| `backtest_runs` | 同上 | 列數與逐列相等 |
| `job_run`、`alert`、`daemon_state`、`rate_limit`、`rerun_request` | `ops` | 逐列相等；時間換算後是同一時刻 |
| `backfill` 的 `unit`、`meta` | `ops` | 28,836 列逐列相等 |
| 瀏覽器 localStorage | `preferences` | 新前端第一次登入且伺服器沒有該偏好時上傳。5173 與 8010 對瀏覽器是兩個網站，資料不互通，所以要從 **5173 登入一次** |
| 瀏覽器待送線條 | 管理者的佇列 | 切換前確認狀態列顯示「已儲存」；殘留的由第一個登入的管理者接手一次 |

行情的實測見 §2.3。狀態資料同日也用副本試過：15 份 JSON 存入 `jsonb` 再取出全部相等；回補進度 28,836 列寫入 0.07 秒；測試資料庫建立加刪除每次約 8 ms；叢集建立加啟動約 0.5 秒。

## 5. 切換程序

時段：避開交易日 08:59～23:45，以及週日 10:00 的每週更新。

使用者先在自己的終端機執行一次（步驟 0）。第一行會要求設定密碼，建議用只含英數、`-`、`_` 的長密碼：

```bash
sudo -u postgres createuser --pwprompt kstock
sudo -u postgres createdb -O kstock kstock
```

再把同一組密碼填進 `.env` 的 `KSTOCK_DB_PASSWORD=`。不要貼到對話裡。

切換當天：

1. 所有分頁確認「已儲存」後關閉。
2. 停 API 與 collector。
3. 用 SQLite 備份 API 備份三個檔案，並記錄列數。
4. 合併程式、`uv sync --all-groups`（少了 `--all-groups` 會移除 qlab 套件）。
5. 建立結構與管理者帳號，移轉工具先核對再 `--apply`（狀態資料與行情）。
6. `deploy/install.sh`：建置前端、換 unit、啟動。
7. 從 5173 登入一次，把瀏覽器偏好上傳；之後改用 `http://localhost:8010`。
8. 跑 §6.2。

**第 6 步啟動之前**出錯，可以中止並照舊啟動，舊資料沒有動過。**啟動之後**只往前修：新的狀態資料只寫進 PostgreSQL，不回 SQLite。

## 6. 驗收計畫

### 6.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V1 使用者隔離 | `uv run pytest tests/server tests/userstate` | 每一個使用者端點都以甲、乙兩人測過：乙讀、改、刪甲的資料一律 404；SSE 收不到對方事件；沒登入時除白名單外全部 401（逐條列舉路由，新路由漏掉也會被抓到） | 修程式 |
| V2 併發 | `uv run pytest tests/userstate tests/daemon` | 多執行緒同時改同一檔線條，版本號不重複、不漏；序號不重複 | 修鎖 |
| V3 檢查會咬人 | 暫時拿掉一處 `user_id` 條件與一處鎖，各跑一次後還原 | 破壞時失敗，還原後通過 | 修測試 |
| V4 沒有殘留 | 新增 lint 規則禁止 `src/` import `sqlite3`；搜尋 `--dev`、`KSTOCK_API_TOKEN`、`Caddy` | 0 筆（ADR 與已結案計畫除外） | 補刪 |
| V5 移轉 | 移轉測試：正常、中途失敗、重複執行、目標非空 | 只有正常情況會寫入，其餘資料庫不變 | 修工具 |
| V6 行情寫入 | `uv run pytest tests/storage tests/ingest` | 重跑冪等、低優先序來源不能覆寫；在四個寫入步驟之間各中斷一次，重啟後兩邊一致 | 修寫入順序或復原 |
| V7 查詢與快取 | `uv run pytest tests/server` | 新舊兩種讀法對同一批標的逐位元組相同；資料版本一換就拿到新資料；快取不超過上限 | 修查詢或失效條件 |
| V8 多人盤中 | `uv run pytest tests/live` | 5 人、10 個分頁時，對來源的請求數與 1 人相同；每個人的自選都有分到名額 | 修名單分配 |
| V9 全套 | 硬邊界全套、`uv run pytest`、前端 lint／test／build／E2E | 0 失敗。基準：2026-12-25 pytest 2,750 通過 | 修到通過，不放寬 |

### 6.2 真實環境

| 項目 | 操作 | 通過標準 |
|---|---|---|
| R1 行情不變 | 切換前後各抓 20 檔的 K 線、籌碼、市值、代碼清單比對 | 同一資料版本下逐位元組相同 |
| R2 個人資料不變 | 比對切換前後的自選、版面、線條 | 內容相同 |
| R3 維運 | `ops status`、`jobs`、`alerts` | 與切換前相同；下一個交易日各工作準時成功 |
| R4 中斷復原 | 在演練叢集停掉 PostgreSQL 再啟動 | 服務自行恢復，未完成的工作補跑 |
| R5 速度 | 首次開啟與換標的；以 `/bars/2330` 40.6 ms、`/chips` 34 ms、市值 66 ms 為基準（2026-12-25 本機中位數） | 首次都不比基準慢；快取命中 ≤ 5 ms |
| R6 重開機與還原 | 重開機一次；把備份還原到拋棄式叢集 | 三個服務自動啟動；還原後列數與雜湊相符 |
| R7 區網（步驟 9） | 用手機登入；從另一台裝置掃這台電腦的埠 | HTTPS 可用；5173、8019 連不到 |

### 6.3 人工

| 項目 | 做法 | 通過標準 |
|---|---|---|
| H1 功能逐項 | 依 [功能對應表](../../flows/frontend_modules.md) 走一遍 | 每項可用 |
| H2 第二個帳號 | 建一個一般使用者登入 | 看到空白的自選與版面，看不到管理者的資料；盤中報價正常 |
| H3 盤中 | 下一個交易日開盤 | 兩個帳號的報價都照常更新 |

## 7. 風險

| 風險 | 處理 |
|---|---|
| 漏加 `user_id` 條件，看到別人的資料 | 存取層一律先綁定使用者才能查；V1 逐路由測、V3 證明測得到 |
| 行情同時存在 PostgreSQL 與 Parquet，可能不一致 | 寫入順序與雜湊紀錄可偵測並自動重建（§2.3）；每週全量核對；V6 在每一步中斷測試 |
| collector 與 API 從此依賴 PostgreSQL | 停機只延後工作，恢復後補跑（R4）；qlab 與回測讀 Parquet，不受影響 |
| 盤中來源的條款風險 | 見 §2.5；請求量不隨人數增加，不對外公開，可隨時關閉 |
| 改動面大：直接受影響的五個測試資料夾有 870 項測試 | 分步驟，每步全綠才往下；契約不變的端點用原測試把關 |
| 沒有回退版本 | 切換前用副本完整演練（步驟 7）；資料備份保留到使用者確認 |
| PostgreSQL 目前監聽 `0.0.0.0:5432` | 新角色有密碼，允許連線的區網裝置理論上也能用它登入，所以要用長密碼；現有防火牆只放行指定裝置，本計畫不更動 |
| 正式版與開發者工具共用資料 | agent-dock 仍連同一個 API，登入誰就改到誰的資料；維運手冊寫明 |

## 8. 要改的決策與文件

- 新 ADR 0014：修改 [ADR 0004](../../decisions/0004-trading-terminal-architecture.md) 與[設計文件](../../design/trading_terminal_architecture.md)的 §3.2「不做多使用者」、D2「放棄 PostgreSQL」、D9「由 Caddy 認證」；修改 D2 的「Parquet 是正本」與 ADR 0012 第 1 條的「單人自用」。
- 硬邊界：新增「`src/` 不得 import `sqlite3`」「`kstock.db` 是最底層」；HB-02 補上「`market` 的資料表只能由 `kstock.storage` 寫」；HB-10 補上 `obs` 可用 `kstock.db`。v1 刪除後，HB-17 與 HB-19 的適用範圍拿掉 `api`。
- 同步 `AGENTS.md`、`ARCHITECTURE.md`、`README.md`、`docs/guides/operations.md`、`docs/guides/concurrency.md`、`docs/flows/`（含圖片重產）與 skill `kstock-project`。

## 9. 實作結果

### 9.1 自動化驗收（2026-12-25，分支上執行）

| 項目 | 結果 |
|---|---|
| V1 使用者隔離 | 通過：逐條列舉路由，未登入一律 401、一般使用者碰管理者端點 403；甲乙兩人互讀、改、刪一律 404；SSE 只收到自己的線條事件 |
| V2 併發 | 通過：版本號與序號不重複、不漏 |
| V3 檢查會咬人 | 逐一拿掉 17 處 `user_id` 條件與 4 處列鎖。第一輪有 4 處鎖、3 處條件測不出來，已補測試；之後除一處外都會失敗。那一處是回測更新的第二道條件，前一句查詢已擋下，編號在資料庫也不可重複 |
| V4 沒有殘留 | 0 筆；硬邊界 HB-23 禁止 `src/` import `sqlite3`（只有一次性的移轉工具與其測試會用到） |
| V5 移轉 | 通過：只核對、正常寫入、中途失敗、重跑、目標非空 |
| V6 行情寫入 | 通過：四個步驟之間各中斷一次都能復原 |
| V7 查詢與快取 | 通過 |
| V8 多人盤中 | 通過：5 人 10 個分頁的請求數與 1 人相同 |
| V9 全套 | pytest 3,031 通過；vitest 878 通過；E2E 功能 205、效能 6 通過；lint 與 build 全過。首屏 150.54 KB（上限 200 KB） |

### 9.2 用正式資料副本的演練（2026-12-25）

| 項目 | 結果 |
|---|---|
| 移轉 | 10 張行情表與全部狀態資料逐列相符，資料版本不變；核對約 1 分 46 秒 |
| R1、R2、R3 | 20 檔 143 個請求逐位元組相同；個人資料與維運狀態相同 |
| R4 | 資料庫停 56 秒後恢復：API 0.1 秒可用，collector 11.1 秒補跑完成 |
| R5（首次／再次，毫秒） | 日K 24.3／1.0、法人 12.1／1.0、融資券 19.3／1.0、市值 62.0／1.6，首次都比原本快。報價首次 4.5（原 3.2，不在基準項內）、再次 0.8 |
| R6 | 備份還原後列數與雜湊相符；**重開機未驗證** |

演練的行程在同一台機器上另起；對正式服務只有讀取（抓 R1 的對照），沒有改動正式資料。

### 9.3 與計畫不同的地方

- 多了 `ops user enable`（恢復停用的帳號）。
- 前端每個請求以 `X-Kstock-User` 標明這一頁代表誰：同一個瀏覽器共用 Cookie，沒有它，換人登入後舊分頁未送完的線條會存進另一個人的帳號。
- 盤中行情的開關由 unit 搬到 `.env`；`install.sh` 發現漏搬會擋下。
- `database_unavailable` 只顯示在燈號，不發告警：告警本身存在資料庫裡。
- 跨標的查詢的 CSV 一樣分頁，下一頁的游標在 `X-Next-Cursor`。
- 官方回補前的自動備份多存一份 `market.dump`；只備份 Parquet 已經無法還原正本。
- 回測結果的「買進持有」改為必填欄位。

### 9.4 正式切換（2026-12-25，行憲紀念日休市）

- 13:02:46 停服務，13:07:15 新版健康檢查通過，停機約 4 分半。
- 移轉先核對再寫入，10 張行情表與全部狀態資料逐列相符，資料版本維持 `2026-12-24+f669d0f0`；三個 SQLite 的備份與來源內容相同。
- 切換後燈號綠；未登入時 API、分塊、`/metrics` 都是 401；只綁本機；首次自動備份成功（行情 303 MB）。
- 發現 `deploy/install.sh` 沒有執行權限，當時改用 `bash` 執行，已修正。
- 已移除 21 個舊 worktree 與 28 個已併入的 `wp/*` 分支。

### 9.5 切換後的確認與未驗證項目

- 使用者 2026-12-25 確認：新舊回應比對、從 5173 登入上傳舊偏好、由 8010 使用正式版。
- **未驗證**：R6 重開機後三個服務自動啟動（服務都已設為開機啟動）；R3 與 H3 的下一個交易日排程與盤中報價（2026-12-28）；H2 第二個帳號尚未建立。
- 已刪除一次性的移轉與比對工具（`deploy/cutover/`）及維運手冊的切換章節，需要時從 git 歷史 `bb34b44` 取回。
- 三個舊 SQLite 檔（`data/app.sqlite3`、`data/run/ops.sqlite3`、`data/run/backfill.sqlite3`）由使用者另行確認後才刪。
