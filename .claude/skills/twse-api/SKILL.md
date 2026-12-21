---
name: twse-api
description: 證交所（TWSE）／櫃買中心（TPEx）官方端點的使用知識：已驗證端點與參數、回應格式（民國年、千分位、--、stat、tables[]、Big5 CSV）、單位（股／張）、HTTP 428 突發限流與退避、休市與尚未公告的判別、錄製 fixture 與 MockTransport 離線測試。凡是要呼叫、解析、新增或除錯 TWSE／TPEx 端點（MI_INDEX、STOCK_DAY、STOCK_DAY_ALL、T86、MI_MARGN、TWT49U、終止上市清單、休市日），或撰寫官方來源 adapter／ingest 工作時使用。
---

# TWSE／TPEx 官方端點

本專案的每日主資料來源（ADR 0004 第 1 條）。寫任何官方端點程式前，先讀完本檔，再看 [references/endpoints.md](references/endpoints.md) 的端點清單。

## 1. 先分清楚「已驗證」與「候選」

- **已驗證**：repo 內有程式在用、有測試的端點（references 第一節）。可以直接照用。
- **候選**：設計上要用、但**尚未實測**的端點（references 第二節，WP-A0 負責）。路徑、參數、欄位、單位都可能不對。動工前先用一次性腳本實測、錄下回應、寫進探勘報告，**不得憑記憶寫 parser**。
- 上櫃（TPEx）：2026-09-11 實測，web 舊端點回 404/302，OpenAPI 需申請 apikey。目前**沒有可用的上櫃每日端點**；拿到端點前，上櫃每日資料走 FinMind（設計文件 R1）。

## 2. 回應格式的固定陷阱

| 陷阱 | 正確處理 |
|---|---|
| 日期是民國年：`'112/08/28'`（rwd／exchangeReport）或 `'1150924'`（OpenAPI，7 碼） | 年 + 1911。兩種格式各有轉換函式：`kstock.adapters.twse.roc_date_to_iso` 與 `normalize_daily_snapshot` 內的 7 碼解析。**交易日一律取回應內的日期，不用請求日或下載日** |
| 數字帶千分位 `"1,234,567"` | 先去逗號再轉型 |
| 缺值是 `""`、`"--"`、`"---"` | 轉成 null，**不得補 0**（0 會被當成真的成交價／量） |
| `stat` 欄：`"OK"` 才有資料；休市或無資料時 `stat` 是一段中文訊息 | 先查 `stat`，再取 `data`；非 OK 時依交易日曆判斷是 `holiday` 還是 `upstream_not_ready` |
| MI_INDEX 新版把多張表放在 `tables[]`，舊版在頂層 `fields`／`data` | 兩種都接；在 `tables[]` 中挑 `fields` 含「證券代號」的那張（`twse_whole_market._extract_table`） |
| 欄位位置會變 | **依欄名找索引**（`fields.index("收盤價")`），不得寫死位置；欄名對不上就 raise，`error_type=upstream_schema_changed` |
| 漲跌符號欄是 HTML 片段（常見於 MI_INDEX） | 不解析它；漲跌由收盤價與前一日收盤價計算 |
| 終止上市清單是 **Big5** CSV、民國年 | `resp.content.decode("big5", errors="replace")`（`universe_history.fetch_terminated_list`） |
| MI_INDEX 歷史回應的「證券名稱」是**今天**的名稱 | 不能當歷史名稱用；代碼重用（例：2432）要靠存在區間切割 |

## 3. 單位

- TWSE 日成交資訊的「成交股數」**已經是股**，不要 ×1000。`TWSEAdapter` 預設 `volume_unit="shares"`。
- 融資融券等報表常以「張」為單位；**每個端點的單位都要在探勘報告逐欄註明**。張→股的轉換只在 adapter 層做（AGENTS 不變量），下游只讀 `volume_shares`。
- 成交金額是新台幣元；價格是元。

## 4. 代碼篩選

- 個股 4 碼；ETF 有 4 碼（`0050`）、5 碼（`00878`）與帶字母的（`00679B`）；權證 6 碼。
- 現有 `SYMBOL_RE = ^\d{4}$` 會**漏掉 5 碼 ETF**。ADR 0004 的宇宙包含 ETF，新程式要用涵蓋 ETF 的篩選，同時排除權證，並寫測試列出上述代碼樣本。

## 5. 限流與禮貌

- TWSE 有**突發式限流**：批次請求累積到一定量後，回 HTTP 428（也見過 429／403），整批封鎖數分鐘；單發請求通常正常。
- 處理：退避 60／180／420 s（`universe_history` 的實作），每次請求之間節流 0.3 s 以上。
- **428 不是「沒資料」**：重試用盡就 raise（`error_type=rate_limited`），不得當成空回應寫入，否則會留下假的缺口。整月抽樣失敗的處理方式是中止並保留 checkpoint。
- 每日排程一天只需少量請求（全市場一次），正常不會觸發；只有大量回補時才需要上述機制。

## 6. 程式寫法（硬邊界）

- 一律用 `httpx.Client(timeout=...)`（`rule:httpx-client-needs-timeout`、`rule:http-via-httpx`），adapter 接受注入的 `session` 參數。
- 服務層（`kstock.ingest` 等）不得 `print`、取日期須帶台北時區（HB-04、HB-05）；寫正本一律經 `ParquetStore`（HB-02）。
- 解析失敗時把原始回應存成現場檔（ADR 0004 D12），日誌記 `run_id`、`source`、`trade_date`、`error_type`。

## 7. 測試：錄製一次，之後全離線

測試禁止連網（HB-12，`tests/conftest.py` 會攔下）。新增端點的流程：

1. 用一次性腳本（放 scratchpad，不入 repo）實際打一次，把回應原樣存成 `tests/fixtures/http/twse/<endpoint>-<YYYYMMDD>.json`；如果有休市日或 `stat` 非 OK 的回應，也各錄一份。
2. 測試以 `httpx.MockTransport` 回放：

```python
import json
from pathlib import Path

import httpx

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http" / "twse"


def _transport(name: str) -> httpx.MockTransport:
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return httpx.MockTransport(lambda request: httpx.Response(200, json=payload))


def test_mi_index_parses_whole_market():
    session = httpx.Client(transport=_transport("mi_index-20261219.json"), timeout=5)
    df = WholeMarketQuotes(session=session).fetch_day("2026-12-19")
    assert df.height > 900
```

3. 必測案例：正常日、休市（`stat` 非 OK）、缺值 `--`、千分位、欄名改變（應 raise）、428（應走退避而不是回空）。

## 8. 新增官方端點的檢查表

- [ ] 實測並錄製回應；探勘報告寫明 URL、參數、欄位對照、單位、發布時間、歷史深度
- [ ] 依欄名解析；缺值轉 null；日期取回應內的值
- [ ] 單位轉換只在 adapter；輸出符合 `models/schema.py`，`source` 欄填 `twse`／`tpex`
- [ ] 錯誤歸入 `error_type`：`network`、`rate_limited`、`holiday`、`upstream_not_ready`、`upstream_schema_changed`
- [ ] MockTransport 測試涵蓋第 7 節的必測案例
- [ ] 跑 lint 全套與 `uv run pytest`
