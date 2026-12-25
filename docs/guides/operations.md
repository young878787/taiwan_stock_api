# 維運手冊：部署、備份與除錯

kstock 看盤終端的常駐行程怎麼裝、怎麼看、壞了怎麼辦。設計依據是
[總體架構](../design/trading_terminal_architecture.md) 的 D9～D12。範本在 [`deploy/`](../../deploy/)。

本文指令在 repo 根目錄執行。`sudo` 開頭的指令**撰寫時沒有執行過**（見各節註記）；Caddyfile 以官方 2.11.9 二進位檔在本機實測過（§2.3）；
`kstock.ops`、`deploy/mark_closed.py`、備份還原、API 查詢指令在演練資料上實際跑過。

## 1. 組成

| 行程 | unit | 做什麼 |
|---|---|---|
| collector | `kstock-collector.service` | 排程抓資料、重建服務層；**唯一**寫正本與 `serve/` 的行程 |
| API | `kstock-api.service` | `127.0.0.1:8010`；讀資料、寫使用者狀態 |
| Caddy | `caddy.service` | 靜態前端、K 線分塊、帳密、反向代理 |

| 路徑（`KSTOCK_DATA_DIR`，預設 `<repo>/data`） | 內容 | 要備份 |
|---|---|---|
| `normalized/` | 正本 Parquet | 是 |
| `app.sqlite3` | 自選股、版面、線條 | 是（無法重建） |
| `run/ops.sqlite3` | 工作紀錄、告警、維運狀態 | 是 |
| `universe/` | 宇宙清單與下市 manifest | 是 |
| `raw/mis/` | 盤中行情留檔（每次請求一行，收盤入庫後壓縮） | 選擇性（刪了就不能重做那天的分K） |
| `quality/` | 盤中分K 每日核對報告 | 否 |
| `serve/` | 服務層分塊 | 否（`ops rerun serving_rebuild` 重建） |
| `quarantine/` | 閘門擋下的批次 | 否 |
| `logs/`、`logs/payloads/` | 分類日誌、失敗時的原始回應 | 選擇性 |

## 2. 安裝

### 2.1 程式與設定

```bash
uv sync --all-groups          # 見 §4：不加參數會移除其他群組的套件
mkdir -p data                 # unit 的 ReadWritePaths 要先存在
chmod 600 .env                # 沒有 .env 就從 deploy/env.example 複製；有就把缺的鍵併進去
pnpm -C web install && pnpm -C web build
```

`.env` 的鍵見 [`deploy/env.example`](../../deploy/env.example)。systemd 與手動 CLI 讀同一個檔：一行一個
`KEY=VALUE`，**值後面不要接 `#` 註解**（systemd 會把註解算進值）、不要寫 `export`（該行會被忽略）。
`KSTOCK_API_TOKEN` 用 `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'` 產生。

Caddy 只送預壓縮檔、不即時壓縮，build 完產生 `.br`：

```bash
.venv/bin/python -c 'import brotli, pathlib, sys
for p in pathlib.Path(sys.argv[1]).rglob("*"):
    if p.suffix in {".js", ".css", ".html", ".svg", ".json"}:
        pathlib.Path(f"{p}.br").write_bytes(brotli.compress(p.read_bytes()))' web/dist
```

### 2.2 systemd unit

```bash
ROOT=$PWD; DATA=$PWD/data     # KSTOCK_DATA_DIR 有改就指到同一處
for u in collector api; do
  sed -e "s|@KSTOCK_USER@|$USER|g" -e "s|@KSTOCK_ROOT@|$ROOT|g" -e "s|@KSTOCK_DATA_DIR@|$DATA|g" \
    deploy/kstock-$u.service | sudo tee /etc/systemd/system/kstock-$u.service >/dev/null
done
sudo systemctl daemon-reload
```

`KSTOCK_LOG_DIR` 指到資料目錄之外時，要加進兩個 unit 的 `ReadWritePaths`。
兩個 unit 直接用 `.venv/bin/python`（不經 `uv run`），systemd 看到的主行程就是服務本身。
`sed` 代換結果通過 `systemd-analyze verify`；安裝到系統層本身沒有執行過。

### 2.3 Caddy

需要 **2.8 以上**。Ubuntu 24.04 套件庫是 2.6.2（不認得 `basic_auth`），請照
[官方安裝說明](https://caddyserver.com/docs/install) 裝新版。

```bash
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile       # 會蓋掉既有設定，先看一下原檔
sudo install -m 600 deploy/caddy.env.example /etc/caddy/kstock.env
sudoedit /etc/caddy/kstock.env                      # 填路徑、帳號、caddy hash-password 的雜湊、API token
sudo mkdir -p /etc/systemd/system/caddy.service.d
printf '[Service]\nEnvironmentFile=/etc/caddy/kstock.env\n' | sudo tee /etc/systemd/system/caddy.service.d/kstock.conf
sudo systemctl daemon-reload && sudo systemctl restart caddy
```

- `caddy` 帳號要走得到 `web/dist` 與 `data/serve`。家目錄權限是 `750` 時：`setfacl -m u:caddy:--x "$HOME"`
  （只給「穿越」權限；沒有以 `caddy` 身分驗證過）。
- 本機用法用瀏覽器開 `http://localhost:8080`（用 `127.0.0.1` 開不到這個站台）。
- 區網用法：改 `kstock.env` 的三行，客戶端要信任自簽 CA
  （通常在 `/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt`，未驗證）。

#### 驗證

2026-12-22 以 Caddy 2.11.9（非 root、`localhost:8080`、真實服務層）實測過下列全部項目，另以瀏覽器走過登入、
換股、重整還原與回測；區網三行只做過 `caddy validate`。`caddy.service` 的 drop-in 與檔案權限沒有實測，第一次部署仍請跑一遍：

```bash
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile --envfile /etc/caddy/kstock.env
B=http://localhost:8080; U=<帳號>                  # curl 會詢問密碼
curl -s -o /dev/null -w '%{http_code}\n' $B/api/v2/system/status                     # 401：沒帶帳密
curl -s -u "$U" $B/api/v2/system/status | head -c 200; echo          # 200 JSON：token 有注入
NAME=$(ls data/serve/bars/daily | grep -m1 '\.kbr$')
curl -sI -u "$U" -H 'Accept-Encoding: br' $B/serve/bars/daily/$NAME   # 200、Content-Encoding: br、immutable
curl -s -o /dev/null -w '%{http_code}\n' -u "$U" $B/serve/manifest.json   # 404
curl -s -o /dev/null -w '%{http_code}\n' -u "$U" $B/metrics               # 404
```

### 2.4 盤中即時行情（選配）

預設關閉。來源是證交所盤中行情網站（MIS），其使用條款禁止未經同意以自動程式下載；這裡**限單人自用、低頻，不得公開或轉送**。
理由見 [ADR 0012](../decisions/0012-intraday-in-api-process.md)。在正式機的 `.env` 設定後重啟 API（collector 不必重啟）：

```bash
KSTOCK_LIVE_SOURCE=mis            # 只在一台機器開；開發機保持 off，免得兩邊各查各的
sudo systemctl restart kstock-api
```

- 只在交易日 08:59～13:35 查詢，最多 100 檔：正在看的 → 自選股 → 市值前段補滿。
- 報價通常落後數十秒到一兩分鐘，狀態列顯示「行情即時／延遲 N 秒／中斷／已收盤」。
- 自動放慢、連續失敗暫停、每日 4,000 次上限都是內建的。來源長期穩定（狀態多半是「即時」）再把
  `KSTOCK_LIVE_INTERVAL_S` 調短，最小 5。
- 分K 從開啟那天起累積。15 分K 在 `prices`（14:30）成功後由 `intraday_bars` 入庫；**分K 只供看盤，不得用於回測**。
- 瀏覽器要重新整理一次才有 15 分、1 時、4 時的按鈕。退回舊版前後端時，存成這三個週期的版面會讀不出來。

**補歷史（選配）**：在 `.env` 填 `FUGLE_API_KEY`（視同金鑰）後，可補 2023-05-23 起的 15 分K。會寫正本，要先停 collector：

```bash
.venv/bin/python -m kstock.backfill_intraday --dry-run     # 不連網；列檔數與請求數
sudo systemctl stop kstock-collector
.venv/bin/python -m kstock.backfill_intraday               # 每分鐘約 55 次；中斷後同一指令即接續
sudo systemctl start kstock-collector
```

每個檔日先與官方日K 核對，不同的不寫入並列出。依官方文件實作，**撰寫時沒有金鑰，沒有對真實端點跑過**；第一次先用 `--symbols 2330` 試一檔。

#### 盤中驗收（開啟後第一個完整交易日）

開盤前就要開著，中途不要重啟 API。`intraday_bars` 跑完後看當天的報告：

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

## 3. 首次啟動順序

回補與 daemon 寫同一份正本，**回補時 collector 必須停著**。歷史回補用官方逐日表，步驟、分批方式、
驗證清單與「對 qlab 研究宇宙的影響」見[官方全市場回補](backfill.md)，**開跑前先讀**。

```bash
sudo systemctl stop kstock-collector 2>/dev/null || true
.venv/bin/python -m kstock.backfill --official --dry-run    # 不連網；列請求量與預估時間
.venv/bin/python -m kstock.backfill --official              # 需連網（撰寫時未執行）；同一指令重下即續傳
.venv/bin/python -m kstock.ops rerun serving_rebuild        # 先建一次服務層
sudo systemctl enable --now kstock-collector kstock-api
.venv/bin/python -m kstock.ops status
```

- `--official` 會拿 collector 鎖（拿不到以 exit 4 結束）。**不帶 `--official` 的 FinMind 回補不拿鎖**，
  同樣要先停 collector，只能靠操作順序。
- collector 首次啟動時，補跑起點是 `daily` 的最後日期（沒有資料就是今天），最多回補 30 天；更早的缺口用 backfill。
- 剛裝好、表還是空的時候會先發三則「沒有任何資料」告警，資料進來後自動解除。

## 4. 升級

```bash
git pull
uv sync --all-groups
pnpm -C web install && pnpm -C web build      # 再做一次 §2.1 的 .br
sudo systemctl restart kstock-collector kstock-api
.venv/bin/python -m kstock.ops status
```

- 只下 `uv sync` 會把 `--all-groups` 之外的群組（qlab／rdagent）從同一個 `.venv` 移除。
- unit 或 Caddyfile 範本有變：重做 §2.2／§2.3。
- **升到線條逐條同步的版本（`app.sqlite3` 第 1 版 → 第 2 版）**：API 啟動時自動遷移，舊程式拒開新版檔案，所以要先備份、
  前後端一起升（舊前端送的是整組寫入的舊格式，會被拒收）：

  ```bash
  sudo systemctl stop kstock-api                # 停了再備份，備份之後不會再有新的寫入
  # 依 §6 備份 app.sqlite3
  git pull && uv sync --all-groups && pnpm -C web install && pnpm -C web build
  .venv/bin/python -c 'import sqlite3; print(sqlite3.connect("data/app.sqlite3").execute("PRAGMA user_version").fetchone())'   # (1,)
  sudo systemctl restart kstock-collector kstock-api
  # 再查一次 user_version，應為 (2,)；打開前端確認線條都在
  ```

  已開著的舊分頁要重新整理。回退＝停 API、還原備份的 `app.sqlite3`（連同移開 `-wal`／`-shm`，見 §6）、換回舊版前後端；
  升級之後畫的線不會留下。舊的 `drawings` 資料表保留在檔案裡沒有刪。
- 重啟時執行中的工作會記為「daemon 重啟時中斷」並自動補跑，不必挑時間；避開 14:30～23:45 比較單純。

## 5. 停止與移除

```bash
sudo systemctl stop kstock-collector kstock-api                  # 暫停
sudo systemctl disable --now kstock-collector kstock-api         # 停用
sudo rm /etc/systemd/system/kstock-{collector,api}.service
sudo rm -r /etc/systemd/system/caddy.service.d/kstock.conf /etc/caddy/kstock.env
sudo systemctl daemon-reload && sudo systemctl restart caddy
```

資料目錄不會被移除。曾下過 `setfacl` 的話：`setfacl -x u:caddy "$HOME"`。

## 6. 備份與還原

SQLite 用備份 API（服務在跑也安全），不要直接 `cp`（WAL 模式會漏資料）：

```bash
BK=~/kstock-backup/$(date +%F); mkdir -p "$BK"
for f in data/app.sqlite3 data/run/ops.sqlite3; do
  .venv/bin/python -c 'import sqlite3, sys; s = sqlite3.connect(sys.argv[1]); d = sqlite3.connect(sys.argv[2]); s.backup(d); d.close()' \
    "$f" "$BK/$(basename $f)"
done
tar -C data -czf "$BK/normalized.tar.gz" normalized universe     # 沒有 universe/ 就拿掉
```

正本每個檔案是原子替換，單檔一定完整；要跨表一致就在非抓取時段備份，或先停 collector。

還原：

```bash
sudo systemctl stop kstock-collector kstock-api
OLD=data/before-restore-$(date +%s); mkdir -p "$OLD" data/run
# 連同 -wal／-shm 一起移開：舊的 WAL 留在還原的資料庫旁邊會弄壞它
mv data/normalized data/serve data/app.sqlite3* data/run/ops.sqlite3* data/run/ingest_state.json "$OLD"/
tar -C data -xzf "$BK/normalized.tar.gz"
cp "$BK/app.sqlite3" data/ && cp "$BK/ops.sqlite3" data/run/
.venv/bin/python -m kstock.ops rerun serving_rebuild
sudo systemctl start kstock-collector kstock-api
```

## 7. 除錯 SOP

燈號 → `status` → `jobs` → `logs` → `payload`。

```bash
# 1. 燈號（經 Caddy 用帳密；直接打 API 要帶 token）
TOKEN=$(grep '^KSTOCK_API_TOKEN=' .env | cut -d= -f2-)
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8010/api/v2/system/status
# 2. 同樣內容的人看版（API 掛了也能用）
.venv/bin/python -m kstock.ops status
# 3. 哪個工作、什麼 error_type、哪個 run_id
.venv/bin/python -m kstock.ops jobs --since 1d --state failed     # 或 retry_wait、quarantined
# 4. 那次執行的完整日誌
.venv/bin/python -m kstock.ops logs --run <run_id>
# 5. 保存下來的上游原始回應
.venv/bin/python -m kstock.ops payload <run_id>
zcat data/logs/payloads/<run_id>/<檔名>.json.gz | python3 -m json.tool | head -40
```

其他：`ops alerts --open`、`ops logs --category quality --level WARNING --since 3d`、
`journalctl -u kstock-collector -n 100`（啟動失敗、watchdog 的 traceback 在這裡）。

`ops rerun <工作> [--date D]`：collector 在跑時排隊給它執行，沒在跑時 CLI 拿鎖自己做。重跑是冪等的；
手動執行**只試一次**，不重試。

### 燈號對照

`/api/v2/system/status` 的 `reasons[].rule`：

| rule | 燈 | 意思 | 先做什麼 |
|---|---|---|---|
| `heartbeat_stale` | 紅 | collector 超過 300 秒沒心跳 | `systemctl status`、`journalctl`，見 §8.6 |
| `freshness_lag` | 紅 | `daily` 16:00、`institutional` 19:00、`margin` 23:30 後仍沒有當日資料 | 查對應工作 |
| `job_failed` | 紅 | 某工作最近一次結果是失敗 | SOP 3～5 |
| `quarantine_open` | 紅 | `data/quarantine/` 有批次 | §8.5 |
| `disk_low` | 黃／紅 | 剩餘 < 10 GB／< 2 GB | §8.4 |
| `quality_mismatch` | 黃 | `cross_check` 有跨來源不一致 | `ops logs --category quality --since 3d`；下次比對無差異即解除 |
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
`institutional` 19:00、`margin` 23:30、`corporate` 23:45、`cross_check` 12:00；`intraday_bars` 接在 `prices` 之後，30 分鐘內要完成。

## 8. 常見情境

### 8.1 臨時休市（颱風等）

休市日清單**不含臨時停市**。不處理的話，各工作會以 `upstream_not_ready` 重試到截止後轉紅，不會自己知道。
宣布後盡早標記（工作觸發前標好，就不會有失敗紀錄）：

```bash
sudo systemctl stop kstock-collector
.venv/bin/python deploy/mark_closed.py 2026-12-21 --note 颱風停市      # 撤銷加 --open
sudo systemctl start kstock-collector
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

TWSE 是突發式限流（HTTP 428 或 HTML 封鎖頁），FinMind 是 402／429。collector 會自己退避重試。
期間**不要**反覆 `ops rerun` 或同時跑 backfill；同一出口 IP 的其他抓取程式也要停。截止後仍失敗，隔幾十分鐘再 `rerun` 一次。

### 8.4 磁碟滿

本節依程式推論，**沒有實測磁碟寫滿**。正本以暫存檔＋原子替換寫入，寫一半失敗不會弄壞舊檔；該工作會以 `bug` 失敗。

```bash
df -h data; du -sh data/* | sort -h
```

可刪：`data/logs/payloads/` 的舊資料夾（本來就只留 90 天）、`data/serve/`（停 collector 後刪，再重建）、
`data/quarantine_resolved/`、`data/before-restore-*`、舊備份、驗證完的 `data/backups/`（回補前備份）。**不可刪** `normalized/` 與兩個 SQLite。清出空間後 `ops rerun` 失敗的工作。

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
狀態列「離線，待送 N 筆」代表存檔本身送不出去：內容留在那個瀏覽器，連上後自動補送，**這時不要清除瀏覽器資料**。

```bash
curl -N -H "Authorization: Bearer $KSTOCK_API_TOKEN" http://127.0.0.1:8010/api/v2/user/events   # 直接打 API：25 秒內應出現心跳
curl -N -u <帳號> https://<網域>/api/v2/user/events                                              # 經 Caddy：同樣要即時出現
```

前者正常、後者卡住：中間有會緩衝的代理。Caddy 的 `reverse_proxy` 對 `text/event-stream` 會立即送出，範本不需額外設定（尚未在部署環境實測）。
重啟 `kstock-api` 時會先結束這些連線，瀏覽器約 2 秒後自動重連並補取一次。

### 8.8 盤中行情中斷或分K 沒有入庫

中斷不影響日K 與盤後工作，**不要反覆重啟 API**，它會自己放慢再恢復。

```bash
curl -s -H "Authorization: Bearer $TOKEN" 'http://127.0.0.1:8010/api/v2/live/quotes?symbols=2330'   # status.reason
.venv/bin/python -m kstock.ops logs --category api --since 1d --level WARNING                       # live_* 事件
```

| `status.reason` | 意思 |
|---|---|
| `starting` | 剛開盤或剛啟動，還沒收到第一份快照 |
| `failures` | 連續失敗 10 次，暫停 5 分鐘 |
| `stale` | 查得到，但快照落後超過 5 分鐘 |
| `daily_limit` | 到達當日上限 |

- 全天沒有行情：先查 `.env` 是否為 `mis`、日誌有沒有 `live_already_running`（另一個 API 程序占著鎖）。
- 分K 沒入庫：留檔還在 `data/raw/mis/<日期>.jsonl` 就代表還沒處理，日K 補齊後 `ops rerun intraday_bars --date <日期>`。
- 某檔某天沒有分K：看 `data/quality/intraday-<日期>.json` 的 `rejected`，有列出與官方日K 不同的欄位。

## 9. 演練紀錄（2026-12-22）

機器：16 核、15 GiB、Ubuntu 24.04（systemd 255、kernel 7.0）、Python 3.12.3。
以暫時性**使用者** unit（`kstock-drill-*`）跑真實 daemon／API，官方端點換成錄製樣本、時鐘加固定偏移、
禁止對外連線。腳本在 [`deploy/drills/`](../../deploy/drills/)：

```bash
.venv/bin/python deploy/drills/run_drills.py --workdir <空資料夾> [typhoon quarantine kill watchdog catchup schema dead]
```

| 項目 | 結果 |
|---|---|
| `kill -9` collector | 10.5 秒後新行程 READY；11.0 秒補跑完成；被中斷的工作記失敗並另起補跑成功 |
| 主迴圈卡住（`WatchdogSec=120` 原值） | 注入後 114 秒 systemd 判逾時（自最後一次心跳起算 120 秒）；注入後 125.7 秒新行程就緒，journal 有 traceback |
| 停機跨 2 個交易日後重啟 | 2.2 秒依日期順序補齊 12-21、12-22（價量、籌碼、服務層） |
| 上游改欄名 | 14:30 觸發後 0.7 秒 API 紅燈（工作失敗後 0.1 秒）、webhook 送達；SOP 1～5 查到原始回應 1.9 秒（腳本執行時間，非人工）；修正重跑後立即綠燈，告警 54.8 秒後解除 |
| collector 死掉且不重啟 | API 293.8 秒後紅燈（`heartbeat_stale`）；**沒有任何告警** |
| 颱風停市 | 16:00 紅燈；`mark_closed.py` ＋ `rerun` → `skipped_holiday`、綠燈 |
| 閘門隔離 | 紅燈；上游恢復後重跑成功、移走批次 → 綠燈 |
| API 沙箱下跑回測（spawn 子行程） | 完成（`state=done`） |
| 停止服務（SIGTERM） | collector 0.1 秒、API 0.2 秒，systemd 都視為正常停止 |

記憶體（正本唯讀副本；`serving_rebuild` 單一行程、多執行緒）：

| 規模 | 耗時 | cgroup 峰值 |
|---|---|---|
| 實際正本（1,260,047 列、444 檔） | 14 秒 | 616～640 MiB |
| 合成全市場（7,560,282 列、2,664 檔） | 77～81 秒 | 2,497～2,901 MiB |

collector `MemoryMax=4G`（3G 對全市場峰值只剩約 6% 餘量）；全市場重建期間心跳最大間隔 33.7 秒。
API 在全市場服務層上 1,200 個請求、32 併發，峰值 452 MiB；逐檔回測 5 檔（2008～2026）時 cgroup 峰值 230 MiB；
`MemoryMax=2G`。`weekly_refresh` 的覆蓋率統計在合成全市場資料上 maxrss 1.0 GiB。

沙箱限制：**使用者** unit 會忽略 `ProtectSystem`、`ReadWritePaths` 等掛載類選項，演練改用 Landlock 模擬寫入限制，
另以 `strace` 稽核（`deploy/drills/audit_sandbox.py`）：collector 與 API 只寫資料目錄，API 不寫正本與 `serve/`。
系統層 unit 的沙箱選項**沒有在系統層實際啟用過**，首次啟動後請看 `journalctl -u kstock-collector -u kstock-api`。
