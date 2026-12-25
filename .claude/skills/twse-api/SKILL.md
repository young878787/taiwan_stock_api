---
name: twse-api
description: 證交所（TWSE）／櫃買中心（TPEx）／公開資訊觀測站官方端點的使用知識：已驗證與已實測端點（2026-12-21，含歷史深度：上市行情 2004-02-11、上櫃行情 2007-04-23、T86 2012-05-02、上櫃法人 2014-12-01）、回應格式（民國年、千分位、--、stat、tables[]、重複欄名、Big5 CSV）、單位（股／張）、發布時點與成交量分段補齊、HTTP 428 與 HTML 封鎖頁限流、休市與尚未公告的判別、錄製 fixture 與 MockTransport 離線測試。凡是要呼叫、解析、新增或除錯 TWSE／TPEx 端點（MI_INDEX、dailyQuotes、STOCK_DAY、STOCK_DAY_ALL、T86、TWT38U／44U／43U、MI_MARGN、TWT49U、exDailyQ、MFI94U、insti／margin、重大訊息 t51sb10、終止上市清單、休市日、ISIN 一覽表），撰寫官方來源 adapter／ingest／歷史回補工作時使用。
---

# TWSE／TPEx 官方端點

本專案的每日主資料來源（ADR 0004 第 1 條），也是歷史回補的主來源（[ADR 0008](../../../docs/decisions/0008-official-history-sources.md)；不再使用 FinMind，見 [ADR 0015](../../../docs/decisions/0015-official-only-sources.md)）。寫任何官方端點程式前，先讀完本檔，再看 [references/endpoints.md](references/endpoints.md) 的端點清單。

## 1. 先分清楚「已驗證」「已實測」與「候選」

- **已驗證**：repo 內有程式在用、有測試的端點（references 第一節）。可以直接照用。
- **已實測**：2026-12-21 實際打過、確認了歷史深度與欄位，但還沒有程式與錄製樣本（references 第二節）。照表寫 parser 前，仍要先錄製 fixture（第 8 節）。
- **候選**：設計上要用、但**尚未實測**的端點（references 第三節，WP-A0 負責）。路徑、參數、欄位、單位都可能不對。動工前先用一次性腳本實測、錄下回應、寫進探勘報告，**不得憑記憶寫 parser**。
- 上櫃（TPEx）：舊網站 `/web/...` 端點已失效（2026-09-11 回 404/302）；**新版網站 `https://www.tpex.org.tw/www/zh-tw/...` 免金鑰可用**（2026-12-21 實測，行情從 2007-04-23 起）。OpenAPI 當天也免金鑰，但只有最新一天。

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
| **TPEx 早期無成交列的價格寫成 `0.00`**（2007、2010 年），2014 年起改成 `---` | **以成交股數為 0 判定無成交**，開高低收寫 null；不能只靠缺值符號，否則會寫入收盤價 0 |
| TPEx 行情表版式隨年代變：2007 年 17 欄、2026 年 19 欄；早期另有「管理股票」表 | 依欄名解析，兩種都接；`fields[0]=="代號"` 的表全部合併 |
| **欄名重複**：MI_MARGN（融資、融券各一組「買進、賣出…」）、TPEx 三大法人（7 組「買進股數、賣出股數、買賣超股數」，沒有 `groups`） | 依「欄組位置」解析（位置見 references），並寫自我檢查（例：外資合計 = 不含自營商 + 外資自營商、三大法人合計 = 各法人買賣超加總），對不上就 raise `upstream_schema_changed` |
| 表頭摘要不可信：TPEx 2007-04-23 的 subtitle 寫「總成交股數: 0股」，但個股列有量 | 只用個股列，不用 subtitle／summary 的合計 |
| 欄名帶空白或全形空白：`'主旨 '`（OpenAPI t187ap04_L）、`'日\u3000期'`（MFI94U）、名稱欄尾端補空白（exDailyQ） | 比對欄名與取值前一律 `strip()`，全形空白也要處理 |
| 一份行情表混有多種證券：MI_INDEX 有 ETF、ETN、特別股（2881A）、TDR；TPEx 行情含權證（一天 1.3 萬列） | 依 instrument 表分類與篩選，不靠代碼長度猜（第 5 節） |
| 終止上市清單是 **Big5** CSV、民國年 | `resp.content.decode("big5", errors="replace")`（`universe_history.fetch_terminated_list`） |
| **ISIN 一覽表是 cp950 的 HTML，不是 JSON**；ETF、ETN、存託憑證、受益證券、特別股的「產業別」欄是空的 | 證券種類看分段標題列，由分段補產業別（證交稅率靠它）；特別股留空；權證分段整段略過；興櫃頁沒有分段列。頁面不做 HTML 跳脫，名稱含裸 `&`，不要 unescape（`kstock.adapters.isin`） |
| MI_INDEX 歷史回應的「證券名稱」是**今天**的名稱 | 不能當歷史名稱用；代碼重用（例：2432）要靠存在區間切割 |

## 3. 發布時點：成交量會分段補齊

官方的開高低收在首次公告時就是最終值，**成交量、金額、筆數不是**（第三方 2026-12-02～04 監測，references 第四節）：

- 上市 `MI_INDEX` 約 14:00 首次出現時，只含整股一般交易；14:45 前後加入零股與盤後定價；17:30 前後加入鉅額交易。補量期間，不同快取會交替回傳新舊版本。
- 上櫃 `dailyQuotes` 14:52 出現時已含零股與盤後定價；17:46 加入鉅額交易。

所以每日工作分兩段：`prices`（14:30，開高低收加暫值量）與 `prices_final`（18:00，相隔 ≥1 分鐘抓兩次一致、`BFIAUU` 已公布才採用）；見 `contracts/jobs.json` 與設計文件 D10。**回補過去的日期取到的都是最終值。**

三大法人表疑似也會更正：2026-12-17 抽樣 299 檔中有 24 檔與 FinMind 不同，2026-08-26 則 0 差異；確認前，`cross_check` 次日重抓覆寫。

## 4. 單位

- TWSE／TPEx 日行情的「成交股數」**已經是股**，不要 ×1000。`TWSEAdapter` 預設 `volume_unit="shares"`。三大法人（T86、TPEx insti）也是股。
- 融資融券（MI_MARGN、TPEx margin/balance）以「張」為單位，×1000 後與庫內 FinMind 值 0 差異；外幣交易 ETF（代號第六碼 K、C）一張是 100 單位，例外處理。**每個端點的單位都要在探勘報告逐欄註明**。張→股的轉換只在 adapter 層做（AGENTS 不變量），下游只讀 `volume_shares`。
- 成交金額是新台幣元；價格是元。

## 5. 代碼篩選

- 個股 4 碼；ETF 有 4 碼（`0050`）、5 碼（`00878`）與帶字母的（`00679B`）；權證 6 碼。
- 現有 `SYMBOL_RE = ^\d{4}$` 會**漏掉 5 碼 ETF**。ADR 0004 的宇宙包含 ETF，新程式要用涵蓋 ETF 的篩選，同時排除權證，並寫測試列出上述代碼樣本。

## 6. 限流與禮貌

- TWSE 有**突發式限流**：批次請求累積到一定量後，回 HTTP 428（也見過 429／403），整批封鎖數分鐘；單發請求通常正常。
- **另一種形式：HTTP 200 但內容是 HTML 封鎖頁**（第三方實測）。先檢查 `content-type` 含 `json` 再解析；不是 JSON 一律歸 `rate_limited`，不得歸 `upstream_schema_changed`，也不得當成空回應。
- 處理：退避 60／180／420 s（`universe_history` 的實作）。每日排程每次請求間隔 0.3 s 以上；**大量回補對 TWSE 每分鐘不超過 10 次**（第三方實測安全值）。TPEx 第三方實測每秒 4 次未被擋，但行情檔約 2 MB，偶爾讀到一半斷線（`IncompleteRead`），要重試。
- **428 不是「沒資料」**：重試用盡就 raise（`error_type=rate_limited`），不得當成空回應寫入，否則會留下假的缺口。整月抽樣失敗的處理方式是中止並保留 checkpoint。
- 每日排程一天只需少量請求（全市場一次），正常不會觸發；只有大量回補時才需要上述機制。

## 7. 程式寫法（硬邊界）

- 一律用 `httpx.Client(timeout=...)`（`rule:httpx-client-needs-timeout`、`rule:http-via-httpx`），adapter 接受注入的 `session` 參數。
- 服務層（`kstock.ingest` 等）不得 `print`、取日期須帶台北時區（HB-04、HB-05）；寫正本一律經 `ParquetStore`（HB-02）。
- 解析失敗時把原始回應存成現場檔（ADR 0004 D12），日誌記 `run_id`、`source`、`trade_date`、`error_type`。

## 8. 測試：錄製一次，之後全離線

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

3. 必測案例：正常日、休市（`stat` 非 OK）、缺值 `--`、千分位、欄名改變（應 raise）、428 與 HTML 封鎖頁（應走退避而不是回空）；TPEx 另測 17／19 欄兩種版式與 `0.00` 無成交列。

## 9. 新增官方端點的檢查表

- [ ] 實測並錄製回應；探勘報告寫明 URL、參數、欄位對照、單位、發布時間與更正時點、歷史深度與版式變化
- [ ] 抽樣與庫內既有資料逐筆比對，差異為 0 或逐筆解釋
- [ ] 依欄名解析；缺值轉 null；日期取回應內的值
- [ ] 單位轉換只在 adapter；輸出符合 `models/schema.py`，`source` 欄填 `twse`／`tpex`
- [ ] 錯誤歸入 `error_type`：`network`、`rate_limited`、`holiday`、`upstream_not_ready`、`upstream_schema_changed`
- [ ] MockTransport 測試涵蓋第 8 節的必測案例
- [ ] 跑 lint 全套與 `uv run pytest`
