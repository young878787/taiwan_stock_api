# 測試

現行規則以此為準（[ADR 0001](../decisions/0001-docs-structure.md)）。

## 指令

```bash
uv sync                                       # 建立 .venv、安裝依賴（含 dev 群組）
uv run pytest                                 # 全部測試（完全離線、HTTP 全 mock；本機要裝 PostgreSQL 16）
uv run pytest tests/adapters/test_adapter_finmind.py   # 單一檔案
uv run pytest -k backtest                     # 依名稱挑選
uv run pytest --collect-only -q | tail -1     # 測試數量（以此為準，文件不寫死數字）
```

## 分層節奏

| 層 | 時機 | 指令 |
|---|---|---|
| L0 | 改什麼跑什麼 | `uv run pytest tests/<領域>/test_<模組>.py` 或 `-k <關鍵字>` |
| L1 | 單一功能完成 | `uv run pytest -k <領域>`（adapter／storage／backtest／qlab） |
| L2 | commit 前 | `uv run pytest` 全部，必須 0 failed |

## 規則

- 測試全部離線，不需網路或 `FINMIND_TOKEN`；勿在測試打真實 API。**由 `tests/conftest.py` 的 autouse fixture 強制**（HB-12）：連往非本機位址或解析外部網域即 `RuntimeError`（含 yfinance 用的 `curl_cffi`），請改用 `httpx.MockTransport` 或錄製的 fixture。
- 測試依領域分資料夾（資料夾直接底下的程式檔上限 10）：`adapters/`、`contracts/`（契約完整性，HB-15；共用函式在 `contracts_support.py`。子資料夾**不得再放 `conftest.py`**：沒有 `__init__.py` 時它會以同名模組蓋掉根層 `conftest`，其他測試的 `from conftest import …` 會失敗）、`docs/`（文件一致性，HB-13）、`features/`、`pipeline/`、`qlab/`、`storage/`、`universe/`；根層只放 `conftest.py` 與 `test_settings.py`。不加 `__init__.py`，因此**不同資料夾不得有同名測試檔**。
- **資料庫**：每次執行由 `tests/pg_cluster.py` 起一個只走 Unix socket 的拋棄式 PostgreSQL，用到資料庫的測試各得一個由樣板複製的新資料庫，結束即刪。測試不讀 `.env` 的 `KSTOCK_DB_*`，碰不到正式的 5432；只需要 PostgreSQL 的程式（`initdb`、`pg_ctl`、`pg_dump`、`pg_restore`），不需要它的服務在跑。
- 共用 fixture 在 `tests/conftest.py`：`make_daily_bars()`、`test_settings`（tmp_path 與資料庫都隔離）、`store`、`duck`；帳號用 `ensure_user()`。
- 修 bug 先寫能重現的測試；不得為了過關弱化或跳過有效測試。
- 無前視偏差由 `test_portfolio_backtest_no_lookahead` 驗證。

## Lint

lint 設定由個人工具箱部署（`ruff.base.toml`、`ruff.toml`、`rules/`、`scripts/check_*.py`、`.github/workflows/lint.yml`）：

```bash
uvx ruff@0.17.5 check .
uvx --from ast-grep-cli@0.51.2 ast-grep test && uvx --from ast-grep-cli@0.51.2 ast-grep scan
python3 scripts/check_file_lines.py && python3 scripts/check_dir_files.py && python3 scripts/check_lint_sync.py
```

### 導入時基準（2026-12-17）

導入工具箱時既有程式有 ruff 24 項、ast-grep 2 項、行數上限 2 項、檔數上限 2 項違規，**已於 2026-12-17 全部清零**（結構整理見 [計畫書](../plans/completed/2026-12-17-qlab-restructure.md)、[ADR 0003](../decisions/0003-qlab-structure.md)）。新程式不得再增加；例外只能用壓制註解並寫理由：

- `src/qlab/factor_analysis.py` 的 `os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", …)`：MLflow 只從 `os.environ` 讀此旗標、無程式介面可傳（`# ast-grep-ignore: no-environ-write`）。
- `src/qlab/agent/rdagent_runner.py` 的 `run_rdagent` 提供 `timeout` 參數與 `qlab rdagent --timeout`，**預設不設限**：RD-Agent 演化迴圈常跑數小時，預設中斷會浪費 LLM 費用。要限制時間須明確指定。
- `src/kstock/server/routers/user/events.py` 的 `user_events`：SSE 端點，本體只建立串流、不做 I/O（`# ast-grep-ignore: routes-must-be-sync`）。

專案硬邊界的完整清單與範圍見 [hard-boundaries.md](hard-boundaries.md)。

CI 只跑 lint，**不跑 pytest**（把 pytest 加進 CI 已列入規劃，使用者 2026-12-21 決定暫不實作，見 [hard-boundaries.md](hard-boundaries.md) 第三節）；CI 綠燈不代表測試通過，commit 前仍須在本機跑 L2。
