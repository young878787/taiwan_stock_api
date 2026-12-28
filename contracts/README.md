# contracts：跨語言契約（WP0）

所有工作包（WP）的共同依據。設計背景見[設計文件 §6](../docs/design/trading_terminal_architecture.md)，理由見 [ADR 0007](../docs/decisions/0007-wp0-contracts.md)。這裡的檔案是機器可讀的規格：程式與測試直接讀取，文件只負責說明。

## 檔案

| 檔案 | 內容 | 誰讀 |
|---|---|---|
| `indicators.json`（+ `.schema.json`） | 指標目錄：參數、輸出、暖機運算式、公式、容許誤差 | WP-C、WP-F2、`GET /api/v2/indicators` |
| `cost_schedule.json`（+ `.schema.json`） | 成本表：類別（stock／etf／etn／bond_etf／day_trade_stock）× 生效區間、類別判定規則 | `kstock.backtest`、`engine.py` 的預設費率 |
| `price_limits.json`（+ `.schema.json`） | 漲跌幅與升降單位的生效區間；供回測判定異常價格（B10）與漲跌停能不能成交（B23，設定開啟才用） | `kstock.quality.price_jumps`、`kstock.backtest.sim.limits` |
| `jobs.json`（+ `.schema.json`） | collector 工作表：觸發、重試、截止、連鎖、燈號截止（freshness） | WP-K、WP-J（`kstock.obs.health`） |
| `strategy_spec.schema.json` | 回測請求 StrategySpec v2（五種積木、投組、只做多；`weight` 只由 `kbt` 產生） | `kstock.backtest`、前端回測表單 |
| `optimize_spec.schema.json` | 參數最佳化請求；`also` 讓一個值寫進多個位置，`ordered` 是跨積木的大小順序 | `kstock.backtest.optimize`、前端最佳化頁 |
| `strategy_blocks.json`（+ `.schema.json`） | 策略積木目錄；由 `uv run python -m kstock.backtest.blocks` 產生，不手改 | 同上兩者 |
| `drawing.schema.json` | 線條持久化（錨點為原始價＋交易日，畫在分K 上的另帶時刻） | WP-E、WP-F3 |
| `log_event.schema.json` | JSONL 日誌事件欄位與 `error_type` | WP-J、`kstock.ops` |
| `api/*.schema.json` | API v2 請求／回應（共用定義 `api/common.schema.json`） | WP-D（測試以此驗證回應）、WP-F1 |
| `examples/<schema>/valid_*.json`、`invalid_*.json` | 每個 Schema 的合規／違規範例 | `tests/contracts/` |
| `api/live_quotes.schema.json`、`api/live_focus_request.schema.json`、`api/bars_intraday.schema.json` | 盤中行情（查詢回應與 SSE `quote` 事件同一格式）、正在看的標的與使用中的自選清單、15 分K | `kstock.live`、`web/src/ui/live/` |
| `fixtures/kbr/` | KBR1 位元組樣本＋`manifest.json`（期望解碼值、長度、sha256、錯誤代碼） | WP-B、WP-F1 |
| `fixtures/indicators/` | 指標黃金樣本：輸入 OHLCV＋每組參數的期望輸出 | WP-C、WP-F2 |
| `fixtures/adjust/` | 復權樣本：前／向後復權因子、線條錨點換算 | WP-B、WP-F1、WP-F3 |
| `fixtures/resample/` | 週／月重採樣樣本：分桶、無成交、先復權再重採樣、暫值標示 | WP-F2、WP-D |
| `fixtures/quotes/` | 最後交易日行情樣本：漲跌基準（除權息、停牌、首日上市）、均量視窗、缺值與暫值 | `kstock.serving.quotes`、前端 `quoteOf` |
| `fixtures/backtest/` | 回測撮合與記帳樣本：每例標明涵蓋計畫書 2.4 的哪幾條規則（B1～B20；另有 B23 漲跌停、B24 內建出場、B25 單檔權重，見 [ADR 0019](../docs/decisions/0019-backtest-fills.md)），含完整交易、權益與指標 | `kstock.backtest` |
| `tools/` | 參考實作（`kbr1.py`、`indicators_ref.py`、`adjust_ref.py`、`resample_ref.py`、`quotes_ref.py`、`backtest_ref.py`）、回測案例 `backtest_cases.py` 與樣本產生腳本 `gen_fixtures.py` | 只給樣本產生與 `tests/contracts/` 使用 |
| `openapi.v2.json` | 由程式產生（`uv run python -m kstock.server.openapi`） | 前端型別產生 |

## 使用規則

- **正式實作不得 import `tools/`**（HB-14，`rule:contract-tools-not-imported`）：參考實作是裁判，正式實作自己寫，再拿 `fixtures/` 比對。需要契約資料時以檔案讀取。
- **指標比對**：`|actual − expected| ≤ 1e-9 × max(1, |expected|)`，null 必須對 null。輸入含缺值時要報錯，不得靜默處理。日K 的無成交列（價格 null）由呼叫端在計算前剔除，畫面或回應對應列填 null。
- **KBR1**：格式見設計文件 §6.2。解碼器遇到違規樣本，要回報與 `manifest.json` 相同的錯誤代碼（`magic`／`unsupported`／`length`）。
- **成本**：依「成交日」查 `cost_schedule.json`；`status: pending_legislation` 是保守假設，結果要列入 limitations。目前的假設是停徵／減半優惠期滿後恢復原稅率（債券 ETF 2037 起、當沖 2028 起）、受益證券按股票稅率計（稅率待查證）、主動式債券 ETF 按一般 ETF 計（2027 起實際停徵）。
- **週／月重採樣**：週＝ISO 週、月＝曆月；桶的日期＝桶內最後交易日；無成交列（價格 null）不參與價格；**先復權再重採樣**。完整規則見 `tools/resample_ref.py` 開頭，結果須與 `fixtures/resample/` 一致（價格 ≤ 1e-9，量額相等）。
- **API 回應**：WP-D 的路由測試以 `api/` 的 Schema 驗證回應；Schema 是規格，`openapi.v2.json` 是實作的產物。

## 變更流程

1. 改契約時，同一個 commit 要改：設計文件 §6、契約檔、範例、兩端測試；破壞性變更要升版（`KBR2`、`schema_version + 1`），舊版保留一個里程碑。
2. 改指標定義、KBR1、復權或重採樣規則：先改 `tools/` 的參考實作，再重產樣本：

   ```bash
   uv run python contracts/tools/gen_fixtures.py           # 重產並寫入 fixtures/
   uv run python contracts/tools/gen_fixtures.py --check   # 只比對（測試也會跑）
   ```

   樣本的 diff 跟著同一個 commit 提交，審查時可以直接看出數值哪裡變了。
3. 新增 Schema：檔案 `$id` 要等於 `https://kstock.local/contracts/<相對路徑>`，至少要有一個 `examples/<名稱>/valid_*.json`，能寫出的違規情況盡量寫成 `invalid_*.json`；然後在設計文件 §6.3 登錄。
4. 驗證：`uv run pytest tests/contracts`（HB-15；Schema 合法、範例對錯分明、樣本可重產、§6.3 登錄、引擎預設成本＝成本表股票類別）。
