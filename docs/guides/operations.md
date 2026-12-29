# 維運手冊：部署、備份與除錯

kstock 看盤終端的常駐行程怎麼裝、怎麼看、壞了怎麼辦。設計依據是
[總體架構](../design/trading_terminal_architecture.md) 的 D9～D12 與 [ADR 0014](../decisions/0014-single-release-postgres.md)。範本在 [`deploy/`](../../deploy/)。

本文指令在 repo 根目錄執行。服務裝在**使用者層** systemd，除了建立資料庫，都不需要 `sudo`。

## 1. 組成

| 行程 | unit | 做什麼 |
|---|---|---|
| PostgreSQL 16 | 系統的 `postgresql.service` | 行情正本、使用者資料、維運狀態 |
| collector | `kstock-collector.service`（使用者層） | 排程抓資料、重建服務層；**唯一**寫行情與 `serve/` 的行程 |
| API | `kstock-api.service`（使用者層） | `http://localhost:8010`：前端、K 線分塊、API 與登入 |
| 回測 | `kstock-backtest.service`（使用者層） | 從資料庫的佇列一次取一件回測計算；停掉不影響看盤，工作會留在佇列 |

| PostgreSQL schema | 內容 | 要備份 |
|---|---|---|
| `market` | 行情正本（10 張表） | 是（每週） |
| `app` | 帳號、登入狀態、自選股、版面、線條、偏好、回測紀錄 | 是（每天；無法重建） |
| `ops` | 工作紀錄、告警、維運狀態、回補進度 | 是（每天） |

| 路徑（`KSTOCK_DATA_DIR`，預設 `<repo>/data`） | 內容 | 要備份 |
|---|---|---|
| `normalized/` | 行情的 Parquet 快取檔，qlab 與回測讀它。**不要手改**，會被資料庫重建蓋掉 | 否（`ops rebuild-cache` 重建） |
| `serve/` | 服務層分塊 | 否（`ops rerun serving_rebuild` 重建） |
| `backups/postgres/` | 每日自動備份（`KSTOCK_BACKUP_DIR` 可改到別處） | 它就是備份 |
| `universe/` | 宇宙清單與下市 manifest | 是 |
| `run/` | 服務鎖、回測的編譯快取（`numba/`） | 否（自動重建） |
| `raw/mis/` | 盤中行情留檔（每次請求一行，收盤入庫後壓縮） | 選擇性（刪了就不能重做那天的分K） |
| `quality/` | 盤中分K 每日核對報告 | 否 |
| `quarantine/` | 閘門擋下的批次 | 否 |
| `logs/`、`logs/payloads/` | 分類日誌、失敗時的原始回應 | 選擇性 |

正式服務直接跑這個工作目錄的程式。**要改程式先開 worktree**：在這裡切分支或改到一半，下次服務重啟就會載入未完成的版本。

## 2. 安裝

### 2.1 資料庫

第一行會要求設定密碼，用只含英數、`-`、`_` 的長密碼：

```bash
sudo -u postgres createuser --pwprompt kstock
sudo -u postgres createdb -O kstock kstock
```

資料表由程式在第一次連線時自動建立，之後升級也自動更新。資料庫的結構比程式新時（例如退回舊程式），程式會拒絕啟動。

### 2.2 設定與服務

```bash
uv sync --all-groups                                  # 見 §4：不加參數會移除其他群組的套件
cp -n deploy/env.example .env && chmod 600 .env       # 已有 .env 就把缺的鍵併進去
.venv/bin/python -m kstock.ops user add <名稱> --admin  # 第一個帳號；密碼互動輸入
loginctl enable-linger                                # 開機自動啟動，不必先登入
deploy/install.sh --check                             # 只檢查，不做任何變更
deploy/install.sh                                     # 建置前端、安裝 unit、啟動、檢查健康
```

- `.env` 必填 `KSTOCK_DB_PASSWORD`。systemd 與手動 CLI 讀同一個檔：一行一個 `KEY=VALUE`，**值後面不要接 `#` 註解**（systemd 會把註解算進值）、不要寫 `export`（該行會被忽略）。
- `install.sh` 可重複執行；任何一步失敗就停下並說明原因，修好後重跑。
- 三個 unit 都直接用 `.venv/bin/python`（不經 `uv run`），systemd 看到的主行程就是服務本身。

### 2.3 帳號

不開放自行註冊，帳號只能在這台電腦上建立：

```bash
.venv/bin/python -m kstock.ops user add <名稱>        # 一般使用者；管理者加 --admin
.venv/bin/python -m kstock.ops user passwd <名稱>     # 忘記密碼時重設，並登出所有裝置
.venv/bin/python -m kstock.ops user disable <名稱>    # 立即登出並停用；資料保留，enable 可恢復
.venv/bin/python -m kstock.ops user list
```

| | 一般使用者 | 管理者 |
|---|---|---|
| K 線、籌碼、盤中報價、燈號、研究報告 | 可看 | 可看 |
| 自選、版面、線條、回測、偏好 | 只有自己的 | 只有自己的 |
| 工作紀錄、告警明細、日誌、`/metrics` | 不可 | 可看 |

自己改密碼用頂欄的帳號選單。同一帳號 15 分鐘內錯 5 次會暫停登入；30 天沒使用要重新登入。

### 2.4 盤中即時行情（選配）

預設關閉。來源是證交所盤中行情網站（MIS），其使用條款禁止未經同意以自動程式下載；這裡**限家中成員登入後使用、低頻，不得公開或轉送外人**；條款風險由使用者判斷並承擔。
理由見 [ADR 0012](../decisions/0012-intraday-in-api-process.md)、[ADR 0014](../decisions/0014-single-release-postgres.md)。在 `.env` 設定後重啟 API（collector 不必重啟）：

```bash
KSTOCK_LIVE_SOURCE=mis            # 只在一台機器開；開發機保持 off，免得兩邊各查各的
systemctl --user restart kstock-api
```

- 只在交易日 08:59～13:35、**有人開著看盤頁時**查詢：正在看的標的，加上使用中的那份自選清單，最多 100 檔。關掉或隱藏看盤頁 90 秒後停止。
- 開著但 30 分鐘沒有滑鼠、鍵盤、捲動或觸控也會停，狀態列顯示「已暫停更新，動一下就恢復」。
- 13:35～16:00 官方日K 還沒入庫時才打開，每檔補查一次當日收盤行情，只更新日K 與自選清單，不產生分K（[ADR 0021](../decisions/0021-view-backfill.md)）。
- 沒人看的時段沒有分K，之後不會補；日K 與盤後工作不受影響。要累積某檔的分K，就讓看盤頁開著。
- 對來源只有一條輪詢，**人數變多不會多打請求**。
- 報價通常落後數十秒到一兩分鐘，狀態列顯示「行情即時／延遲 N 秒／中斷／已收盤／已暫停更新」。
- 自動放慢、連續失敗暫停、每日 4,000 次上限都是內建的。來源長期穩定（狀態多半是「即時」）再把
  `KSTOCK_LIVE_INTERVAL_S` 調短，最小 5。
- 分K 從開啟那天起累積。15 分K 在 `prices`（14:30）成功後由 `intraday_bars` 入庫；**分K 只供看盤，不得用於回測**。
- 瀏覽器要重新整理一次才有 15 分、1 時、4 時的按鈕。

**補歷史（選配）**：在 `.env` 填 `FUGLE_API_KEY`（視同金鑰）後，可補 2023-05-23 起的 15 分K。會寫正本，要先停 collector：

```bash
.venv/bin/python -m kstock.backfill_intraday --dry-run     # 不連網；列檔數與請求數
systemctl --user stop kstock-collector
.venv/bin/python -m kstock.backfill_intraday               # 每分鐘約 55 次；中斷後同一指令即接續
systemctl --user start kstock-collector
```

每個檔日先與官方日K 核對，不同的不寫入並列出。依官方文件實作，**撰寫時沒有金鑰，沒有對真實端點跑過**；第一次先用 `--symbols 2330` 試一檔。

#### 盤中驗收（開啟後第一個完整交易日）

開盤前就要開著看盤頁（分頁要看得到，隱藏會停止查詢；每 30 分鐘內要動一下，否則會暫停），中途不要重啟 API。`intraday_bars` 跑完後看當天的報告：

```bash
python3 - data/quality/intraday-<日期>.json <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
whole, bars = r["whole_days"], r["bars"]
print("請求", r["requests"], "失敗", r["failures"], "（上限 4,000）")
print("延遲秒數", r["delay_s"])
print("不完整的 K 棒", f"{r['incomplete_bars']}/{bars}")
print("全程無缺漏且與官方日K 相符", f"{r['whole_matched']}/{whole}", "（門檻 95%）")
print("不符", [x["symbol"] for x in r["rejected"]])
PY
```

相符率未達 95%、或全程無缺漏的檔數很少時，先關閉並回報，不要調短間隔。相符率**測不出** K 棒內部高低點的遺漏。
2026-12-24 在開發機跑的第一次驗收**未通過**，數字見[計畫書](../plans/completed/2026-12-23-intraday-realtime.md)。

### 2.5 開放區網（選配，尚未啟用過）

預設只有這台電腦能連。要讓家人用自己的裝置看，必須走 HTTPS，否則程式拒絕啟動：密碼不能在網路上明文傳送，瀏覽器的多分頁鎖也只在 HTTPS 或本機才有。

1. 自建憑證（名稱要含這台電腦在區網的名稱或 IP），每台裝置安裝一次信任。
2. `.env` 填 `KSTOCK_TLS_CERT`、`KSTOCK_TLS_KEY`、`KSTOCK_ALLOWED_HOSTS`（逗號分隔的名稱，不含埠號）。
3. `systemctl --user edit kstock-api` 寫入下面三行，再重跑 `deploy/install.sh`（重裝不會蓋掉這個設定）：

   ```ini
   [Service]
   ExecStart=
   ExecStart=<repo>/.venv/bin/python -m kstock.server --host 0.0.0.0 --port 8010
   ```

4. 防火牆只放行 8010。**PostgreSQL（5432）與開發用的 5173 不要開放**：5173 上的開發工具能在這台電腦執行任何指令。

## 3. 首次啟動順序

回補與 daemon 寫同一份行情，**回補時 collector 必須停著**。歷史回補用官方逐日表，步驟、分批方式、
驗證清單與「對 qlab 研究宇宙的影響」見[官方全市場回補](backfill.md)，**開跑前先讀**。

```bash
.venv/bin/python -m kstock.backfill --dry-run    # 不連網；列請求量與預估時間
.venv/bin/python -m kstock.backfill              # 需連網；同一指令重下即續傳
.venv/bin/python -m kstock.ops rerun serving_rebuild        # 先建一次服務層
deploy/install.sh
.venv/bin/python -m kstock.ops status
```

- 回補會拿 collector 鎖（拿不到以 exit 4 結束）。
- collector 首次啟動時，補跑起點是 `daily` 的最後日期（沒有資料就是今天），最多回補 30 天；更早的缺口用 backfill。
- 剛裝好、表還是空的時候會先發三則「沒有任何資料」告警，資料進來後自動解除。

## 4. 升級

```bash
git pull
uv sync --all-groups
deploy/install.sh          # 建置前端、更新 unit、重啟、檢查健康
```

- 只下 `uv sync` 會把 `--all-groups` 之外的群組（qlab／rdagent）從同一個 `.venv` 移除。
- 升級若含資料庫結構變更，先手動備份一次（§6）。
- 重啟時執行中的回測會標為失敗，重新送出即可；排隊中的回測不受影響。
- 重啟時執行中的採集工作會記為「daemon 重啟時中斷」並自動補跑，不必挑時間；避開 08:59～23:45 比較單純（盤中會斷一小段行情）。
- 已開著的分頁要重新整理才會換成新前端。

## 5. 停止與移除

```bash
systemctl --user stop kstock-collector kstock-api kstock-backtest           # 暫停
systemctl --user disable --now kstock-collector kstock-api kstock-backtest  # 停用
rm ~/.config/systemd/user/kstock-{collector,api,backtest}.service && systemctl --user daemon-reload
```

資料庫與資料目錄不會被移除。

## 6. 備份與還原

collector 每天 03:30 執行 `database_backup`（`pg_dump`，服務在跑也安全），寫到 `KSTOCK_BACKUP_DIR`（預設 `data/backups/postgres/`）：

| 檔案 | 內容 | 頻率與保留 |
|---|---|---|
| `state-YYYYMMDD.dump` | 帳號、個人資料、維運狀態 | 每天，留 7 份 |
| `market-YYYYMMDD.dump` | 行情正本 | 每週，留 4 份 |

**預設位置和資料庫在同一顆硬碟，硬碟壞掉會一起消失**，請把 `KSTOCK_BACKUP_DIR` 指到外接或別台。
備份含密碼雜湊，檔案只有擁有者可讀，不要放到公開的地方。立即備份一次：`.venv/bin/python -m kstock.ops rerun database_backup`。

還原。**先把備份還原到另一個資料庫看過，再動正式的**；下面的指令會用備份蓋掉現有內容：

```bash
systemctl --user stop kstock-collector kstock-api kstock-backtest
set -a; . ./.env; set +a; export PGPASSWORD=$KSTOCK_DB_PASSWORD     # 帶入連線設定
restore() { pg_restore --clean --if-exists --no-owner -h "$KSTOCK_DB_HOST" -p "$KSTOCK_DB_PORT" \
  -U "$KSTOCK_DB_USER" -d "$KSTOCK_DB_NAME" "$1"; }
restore data/backups/postgres/state-<日期>.dump
restore data/backups/postgres/market-<日期>.dump                    # 只要還原個人資料時跳過這行與下一行
.venv/bin/python -m kstock.ops rebuild-cache                        # 由資料庫重建 Parquet
systemctl --user start kstock-collector kstock-api kstock-backtest
.venv/bin/python -m kstock.ops rerun serving_rebuild
```

- 每個 `restore` 都要成功結束（`echo $?` 為 0）才往下；還原到全新的空資料庫也用同樣的指令。
- 還原後 collector 只補跑最近 30 天的缺日，更早的用 backfill。

## 7. 除錯 SOP

燈號 → `status` → `jobs` → `logs` → `payload`。

```bash
# 1. 燈號：畫面底部的狀態列，或 API。先登入取得 Cookie 檔 $J（密碼不會出現在指令列）
J=$(mktemp); read -rp '帳號：' U; read -rsp '密碼：' P; echo
printf '%s\0%s' "$U" "$P" | python3 -c 'import json, sys
u, p = sys.stdin.read().split("\0"); print(json.dumps({"username": u, "password": p}))' |
  curl -s -c "$J" -H 'Content-Type: application/json' --data-binary @- http://localhost:8010/api/v2/auth/login; echo; unset P
curl -s -b "$J" http://localhost:8010/api/v2/system/status
# 2. 同樣內容的人看版（API 掛了、資料庫連不上時也能用）
.venv/bin/python -m kstock.ops status
# 3. 哪個工作、什麼 error_type、哪個 run_id
.venv/bin/python -m kstock.ops jobs --since 1d --state failed     # 或 retry_wait、quarantined
# 4. 那次執行的完整日誌
.venv/bin/python -m kstock.ops logs --run <run_id>
# 5. 保存下來的上游原始回應
.venv/bin/python -m kstock.ops payload <run_id>
zcat data/logs/payloads/<run_id>/<檔名>.json.gz | python3 -m json.tool | head -40
```

用完刪掉 Cookie 檔（`rm "$J"`）：拿到它的人等於登入了這個帳號。

其他：`ops alerts --open`、`ops logs --category quality --level WARNING --since 3d`、
`journalctl --user -u kstock-collector -n 100`（啟動失敗、watchdog 的 traceback 在這裡）。

`ops rerun <工作> [--date D]`：collector 在跑時排隊給它執行，沒在跑時 CLI 拿鎖自己做。重跑是冪等的；
手動執行**只試一次**，不重試。

### 燈號對照

`/api/v2/system/status` 的 `reasons[].rule`：

| rule | 燈 | 意思 | 先做什麼 |
|---|---|---|---|
| `heartbeat_stale` | 紅 | collector 超過 300 秒沒心跳 | `systemctl --user status`、`journalctl --user`，見 §8.6 |
| `database_unavailable` | 紅 | 資料庫連不上（只出現在 `ops status`；此時 API 一律回 503，也不會發告警） | §8.9 |
| `freshness_lag` | 紅 | `daily` 16:00、`institutional` 19:00、`margin` 23:30 後仍沒有當日資料 | 查對應工作 |
| `job_failed` | 紅 | 某工作最近一次結果是失敗 | SOP 3～5 |
| `quarantine_open` | 紅 | `data/quarantine/` 有批次 | §8.5 |
| `disk_low` | 黃／紅 | 剩餘 < 10 GB／< 2 GB | §8.4 |
| `quality_mismatch` | 黃 | `cross_check` 重抓官方表後有更正（已自動覆寫） | `ops logs --category quality --since 3d`；下次重抓無更正即解除 |
| `live_daily_limit` | 只告警 | 盤中行情到達當日請求上限，當天停止查詢，隔天自動恢復 | 不用處理；常發生就查是否有人調短間隔 |
| `rate_limited` | 黃 | 同一工作 1 小時內被限流 3 次以上 | §8.3 |

告警（`KSTOCK_ALERT_WEBHOOK`）同一事件只送一次，解除時送「恢復」；解除最多比工作成功晚約 60 秒。
送達失敗只記日誌、不重送。12 月的 `cost_schedule_review` 黃色告警是成本表期限的年度提醒，
不影響燈號、不會自動解除。**告警由 collector 發出，collector 自己死掉時不會有任何通知**（§8.6）。

### 各 `error_type` 的處置

| error_type | 自動行為 | 你要做什麼 |
|---|---|---|
| `network` | 依工作的間隔重試到截止時間 | 截止後仍失敗：查網路，再 `ops rerun` |
| `rate_limited` | 重試，間隔至少 10 分鐘並退避 | §8.3；不要手動連續重跑 |
| `upstream_not_ready` | 重試到截止，截止前不告警 | 截止後失敗：上游晚發布就稍後 `rerun`；臨時停市見 §8.1 |
| `holiday` | 記 `skipped_holiday` | 不用處理 |
| `upstream_schema_changed` | 不重試，立即紅燈 | §8.2，要改程式 |
| `quality_gate` | 整批隔離、正本不動 | §8.5 |
| `data_conflict` | 以官方新值覆寫並記 audit，黃燈 | 看差異明細，無誤就不用處理 |
| `bug` | 不重試，紅燈 | `ops logs --run` 看 traceback，回報開發；「daemon 重啟時中斷」會自動補跑 |

截止時間（[`contracts/jobs.json`](../../contracts/jobs.json)）：`prices` 16:00、`prices_final` 19:30、
`institutional` 19:00、`monthly_revenue` 23:30、`margin` 23:30、`corporate` 23:45、`cross_check` 12:00、`database_backup` 23:00；`intraday_bars` 接在 `prices` 之後，30 分鐘內要完成。

## 8. 常見情境

### 8.1 臨時休市（颱風等）

休市日清單**不含臨時停市**。不處理的話，各工作會以 `upstream_not_ready` 重試到截止後轉紅，不會自己知道。
宣布後盡早標記（工作觸發前標好，就不會有失敗紀錄）：

```bash
systemctl --user stop kstock-collector
.venv/bin/python deploy/mark_closed.py 2026-12-21 --note 颱風停市      # 撤銷加 --open
systemctl --user start kstock-collector
# 已經失敗的工作逐一重跑，得到 skipped_holiday 後紅燈解除
.venv/bin/python -m kstock.ops rerun prices --date 2026-12-21
.venv/bin/python -m kstock.ops rerun institutional --date 2026-12-21
.venv/bin/python -m kstock.ops rerun margin --date 2026-12-21
.venv/bin/python -m kstock.ops rerun prices_final --date 2026-12-21   # 停市當天要 17:46 之後跑
```

**限制**：週日 10:00 的 `weekly_refresh` 會重抓今年與明年的日曆，把標記蓋回交易日。已記成 `skipped_holiday`
的工作紀錄不受影響，但若該停市日之後還沒有新資料（例如週五停市），週日會出現 `freshness_lag` 紅燈；
週日 10:00 後把近期的停市日**再標一次**。

### 8.2 上游改版（欄名、格式）

改版不重試，工作失敗當下就紅燈。走 SOP 1～5，再看現場的欄名：

```bash
zcat data/logs/payloads/<run_id>/twse-MI_INDEX.json.gz | python3 -c 'import json, sys
for t in json.load(sys.stdin)["tables"]: print(t.get("fields"))'
```

把現場存成回歸樣本（`zcat … > tests/fixtures/http/twse/mi_index/<日期>.json`）→ 先寫失敗的測試 →
改 `src/kstock/adapters/` → 部署（§4）→ `ops rerun <工作> --date <日期>`。

注意：TWSE 回 HTML 封鎖頁算 `rate_limited`，不是改版，要到截止才紅燈。

### 8.3 限流

TWSE 是突發式限流（HTTP 428 或 HTML 封鎖頁）。collector 會自己退避重試。
期間**不要**反覆 `ops rerun` 或同時跑 backfill；同一出口 IP 的其他抓取程式也要停。截止後仍失敗，隔幾十分鐘再 `rerun` 一次。

### 8.4 磁碟滿

本節依程式推論，**沒有實測磁碟寫滿**。快取檔以暫存檔＋原子替換寫入，資料庫以交易寫入，寫一半失敗都不會留下半份；該工作會以 `bug` 失敗。

```bash
df -h data /var/lib/postgresql; du -sh data/* | sort -h
```

可刪：`data/logs/payloads/` 的舊資料夾（本來就只留 90 天）、`data/serve/`（停 collector 後刪，再重建）、
`data/quarantine_resolved/`、`data/before-restore-*`、舊備份、驗證完的 `data/backups/`（回補前備份）。`data/normalized/` 也能由資料庫重建，但 qlab 與回測要用，別先刪它。**不可動** PostgreSQL 的資料目錄。清出空間後 `ops rerun` 失敗的工作。

### 8.5 隔離批次

閘門不過（列數 < 前一交易日 × 0.95（法人 × 0.7）、價格關係不合等）→ 整批寫到 `data/quarantine/<表>/<run_id>.parquet`，
正本不動、該工作**不重試**。同一工作後面的步驟（如上櫃、指數）也沒有執行。

```bash
.venv/bin/python -m kstock.ops jobs --since 1d --state quarantined   # 訊息寫明哪一項不過
.venv/bin/python -c 'import sys, polars as pl; df = pl.read_parquet(sys.argv[1]); print(df.height, "列"); print(df.head())' \
  data/quarantine/<表>/<run_id>.parquet
```

上游資料不全或有誤（多數情況）：等上游修正後重跑，成功了再把批次移走，燈號才會轉綠：

```bash
.venv/bin/python -m kstock.ops rerun prices --date <日期>
mkdir -p data/quarantine_resolved/<表>
mv data/quarantine/<表>/<run_id>.parquet data/quarantine_resolved/<表>/
```

**每日工作的批次目前沒有「確認資料正確、強制入庫」的指令。** 若判定是閘門誤擋（當日檔數真的少了超過 5%），
重跑一樣會被擋：不要手改正本，回報開發處理。移走批次只解除 `quarantine_open`，該日仍然缺資料。

**回補產生的批次**有放行指令 `--accept-quarantine`，見[放行隔離批次](backfill.md#放行隔離批次)。
放行後批次檔仍留在 `data/quarantine/`，要照上面的 `mv` 移走，燈號才會轉綠。

### 8.6 collector 死掉

`Restart=always`（不限次數）＋ `WatchdogSec=120` 會自己拉起。拉不起來時 API 約 300 秒後轉紅，但**不會發任何告警**。
建議在 collector 之外另設檢查，例如 crontab（判斷指令實測過；crontab 本身沒有安裝測試，紅燈期間每次都會送）：

```bash
*/10 * * * * cd /path/to/taiwan_stock_api && .venv/bin/python -m kstock.ops status --json | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin)["overall"] == "red")' || curl -fsS -H 'Content-Type: application/json' -d '{"text":"kstock 紅燈","content":"kstock 紅燈"}' '<webhook 網址>'
```

### 8.7 線條沒有即時同步到另一台裝置

線條存檔走一般請求，即時通知走 `GET /api/v2/user/events`（SSE，每 25 秒一則心跳）。通知斷了只是不即時，切換標的或重新整理仍會讀到最新內容。
狀態列「離線，待送 N 筆」代表存檔本身送不出去：內容留在那個瀏覽器，連上後自動補送，**這時不要清除瀏覽器資料、不要換人登入**（待送的線條會等原本的人再登入才送）。

```bash
curl -N -b "$J" http://localhost:8010/api/v2/user/events     # 25 秒內應出現心跳；$J 見 §7
```

- 兩台裝置要登入**同一個帳號**才會同步，不同帳號的線條互相看不到。
- 重啟 `kstock-api` 時會先結束這些連線，瀏覽器約 2 秒後自動重連並補取一次。

### 8.8 盤中行情中斷或分K 沒有入庫

中斷不影響日K 與盤後工作，**不要反覆重啟 API**，它會自己放慢再恢復。

```bash
curl -s -b "$J" 'http://localhost:8010/api/v2/live/quotes?symbols=2330'                          # status.reason；$J 見 §7
.venv/bin/python -m kstock.ops logs --category api --since 1d --level WARNING                       # live_* 事件
```

| `status.reason` | 意思 |
|---|---|
| `starting` | 剛開盤、剛啟動或剛開始有人看，還沒收到新的快照 |
| `failures` | 連續失敗 10 次，暫停 5 分鐘 |
| `stale` | 查得到，但快照落後超過 5 分鐘 |
| `daily_limit` | 到達當日上限 |

- 沒有請求不一定是故障：沒人開著看盤頁、或開著但 30 分鐘沒動作時，本來就不查。
- 收盤後補查的留檔行帶有 `closed`：成功時列出查完的代碼，失敗時是空的；每檔應該只出現一次。
- 查詢情形看 `data/quality/intraday-<日期>.json`：`failure_kinds` 失敗分類、`batch_symbols` 每批檔數、`focus_wait_s` 換到新標的後等了幾秒（中位數與 95 百分位）。
- 全天沒有行情：先查 `.env` 是否為 `mis`、日誌有沒有 `live_already_running`（另一個 API 程序占著鎖）。
- 分K 沒入庫：留檔還在 `data/raw/mis/<日期>.jsonl` 就代表還沒處理，日K 補齊後 `ops rerun intraday_bars --date <日期>`。
- 某檔某天沒有分K：看 `data/quality/intraday-<日期>.json` 的 `rejected`，有列出與官方日K 不同的欄位。

### 8.9 資料庫連不上

API 回 503（已登入的人不必重新登入），collector 結束後由 systemd 每 10 秒重啟。資料庫恢復後兩者自行接續並補跑，不必手動處理。

```bash
.venv/bin/python -m kstock.ops status            # 紅燈「資料庫連不上」與原因
systemctl status postgresql@16-main              # 系統層服務
```

- 訊息說缺 `KSTOCK_DB_PASSWORD`：`.env` 沒填。說密碼驗證失敗：`.env` 與角色的密碼不同，用 `sudo -u postgres psql -c '\password kstock'` 重設。
- 訊息說「資料庫的結構比程式新」：跑到舊程式，回到最新版再啟動。
- qlab 與 DuckDB 查詢讀 Parquet，資料庫停著也能用。網頁回測要資料庫：服務會每 10 秒重試，排隊中的工作都還在。

### 8.10 行情的快取檔與資料庫不符

collector 啟動與每次寫入前會比對雜湊並自動重建（日誌事件 `market_cache_rebuilt`），`weekly_refresh` 每週全量核對內容。手動重建：

```bash
systemctl --user stop kstock-collector
.venv/bin/python -m kstock.ops rebuild-cache [--table daily] [--year 2026]
systemctl --user start kstock-collector
```

訊息說「有 N 個檔案不在資料庫裡」：有人把檔案放進 `data/normalized/`。寫入會被擋下，把那些檔案移走再重試。

### 8.11 回測一直排隊或失敗

```bash
systemctl --user status kstock-backtest                                                       # 有沒有在跑、記憶體用量
.venv/bin/python -m kstock.ops logs --category backtest --since 1d --level WARNING              # 失敗原因與完整錯誤
```

| 失敗的 `error_type` | 意思 | 怎麼做 |
|---|---|---|
| `invalid_data` | 這份資料做不了（代碼沒有日K、期間太短、復權事件有誤） | 照訊息改設定 |
| `timeout` | 單次回測超過 3 分鐘、最佳化超過 60 分鐘 | 縮小宇宙、縮短期間或減少組合數 |
| `out_of_memory` | 超過服務的記憶體上限（`MemoryMax=5G`） | 同上；看盤不受影響，服務 10 秒後自動恢復 |
| `interrupted` | 服務在執行途中停止或重啟 | 重新送出 |
| `bug` | 程式錯誤 | 上面的日誌有完整 traceback |

- 全部人的工作排同一條隊，一次只跑一件；每人最多 5 件在排隊或執行。
- 日誌出現 `already_running`：另有一個回測服務占著 `data/run/backtest.lock`，同時只能有一個。
- 升級後第一次啟動要重新編譯，第一件工作會多等幾秒。

### 8.12 開發工具與正式服務共用資料

`pnpm -C web dev`（5173，含改程式用的側欄工具）把請求轉給同一個 8010，也要登入。**登入誰，就改到誰的資料**；要試驗就另建一個帳號，並用無痕視窗登入（同一個瀏覽器的 5173 與 8010 共用登入，換人會一起換）。5173 只綁本機，不得開放到區網。

## 9. 演練紀錄（2026-12-25）

機器：16 核、15 GiB、Ubuntu 24.04（systemd 255、kernel 7.0）、Python 3.12.3、PostgreSQL 16.16。
以暫時性使用者 unit（`kstock-drill-*`）跑真實 daemon／API 與拋棄式 PostgreSQL，官方端點換成錄製樣本、時鐘加固定偏移、
禁止對外連線。腳本在 [`deploy/drills/`](../../deploy/drills/)：

```bash
.venv/bin/python deploy/drills/run_drills.py --workdir <空資料夾> [backtest typhoon quarantine kill watchdog catchup database schema dead]
```

| 項目 | 結果 |
|---|---|
| 資料庫停 56 秒後恢復 | API 0.1 秒恢復、不必重新登入；collector 11.1 秒補跑完成 |
| `kill -9` collector | 10.6 秒後新行程 READY；11.1 秒補跑完成；被中斷的工作記失敗並另起補跑成功 |
| 主迴圈卡住（`WatchdogSec=120` 原值） | 注入後 126.0 秒新行程就緒，journal 有 traceback |
| 停機跨 2 個交易日後重啟 | 4.2 秒依日期順序補齊（價量、籌碼、服務層） |
| 上游改欄名 | 觸發後 0.9 秒 API 紅燈（工作失敗後 0.1 秒）、webhook 送達；SOP 1～5 查到原始回應 2.6 秒（腳本執行時間，非人工）；修正重跑後立即綠燈，告警 55.6 秒後解除 |
| collector 死掉且不重啟 | API 294.3 秒後紅燈（`heartbeat_stale`）；**沒有任何告警** |
| 颱風停市 | 16:00 紅燈；`mark_closed.py` ＋ `rerun` → `skipped_holiday`、綠燈 |
| 閘門隔離 | 紅燈；上游恢復後重跑成功、移走批次 → 綠燈 |
| 回測服務超過記憶體上限（演練設 1 GB） | 1.0 秒後工作標為 `out_of_memory`；期間 API 照常回應（19 次、最慢 18 ms）；服務自動重啟，下一件正常完成 |
| 停止服務（SIGTERM） | collector 0.1～0.3 秒、API 0.2 秒，systemd 都視為正常停止 |
| 備份與還原（全部正式資料的副本） | 備份 38.5 秒：狀態 0.2 MB、行情 303 MB；還原約 17 秒，全部表的列數與雜湊相符 |

以下為 2026-12-22 改用 PostgreSQL **以前**的量測，之後沒有重測。

記憶體（正本唯讀副本；`serving_rebuild` 單一行程、多執行緒）：

| 規模 | 耗時 | cgroup 峰值 |
|---|---|---|
| 實際正本（1,260,047 列、444 檔） | 14 秒 | 616～640 MiB |
| 合成全市場（7,560,282 列、2,664 檔） | 77～81 秒 | 2,497～2,901 MiB |

collector `MemoryMax=4G`（3G 對全市場峰值只剩約 6% 餘量）；全市場重建期間心跳最大間隔 33.7 秒。
API 在全市場服務層上 1,200 個請求、32 併發，峰值 452 MiB；逐檔回測 5 檔（2008～2026）時 cgroup 峰值 230 MiB；
`MemoryMax=2G`。`weekly_refresh` 的覆蓋率統計在合成全市場資料上 maxrss 1.0 GiB。

沙箱限制：使用者層 unit 會略過 `ProtectSystem`、`ReadWritePaths` 等檔案系統選項，寫在範本裡只是記錄意圖。
演練以 Landlock 模擬寫入限制、以 `strace` 稽核（`deploy/drills/audit_sandbox.py`，2026-12-22；2026-12-25 加入回測服務重跑）：collector、API 與回測服務只寫資料目錄，API 與回測服務不寫 `normalized/` 與 `serve/`。
