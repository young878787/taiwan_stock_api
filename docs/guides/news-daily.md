# 每日台股新聞日報

`src/kstock/news/` 從公開 RSS 抓取當日新聞，依產業分類產生 Markdown 日報。
不使用付費牆內容、不登入、不改寫來源文字；摘要取 RSS 原文（去除 HTML），
無法判定的項目歸入「未分類」。

## 指令

```bash
uv run python -m kstock.news --date 2026-12-23
uv run python -m kstock.news --date 2026-12-23 --source yahoo --dry-run
uv run python -m kstock.news --date 2026-12-23 --max-items 20 --output-dir docs/news/日報
```

- `--date` 預設今天（Asia/Taipei）；日期以 RSS 發佈時間轉台北時間後判定。
- 預設輸出 `<專案根目錄>/docs/news/日報/YYYY-MM-DD.md`；同日重跑以原子覆寫
  同一檔案（不追加、不重複），日報內容不含產生時間等揮發欄位。
- `--source` 可重複或逗號分隔，值為 `src/kstock/news/sources.py` 登記的 id；
  單一來源失敗只記入日報「來源狀況」，其他來源照常；全部來源失敗時不覆寫
  既有日報並以 exit code 1 結束。
- 測試全部離線（`httpx.MockTransport`），見 `tests/news/`。

## 來源

只登記實測過的公開端點（2026-12-23 以 `curl` 實測）：

| id | 來源 | 實測結果 |
|---|---|---|
| `yahoo` | Yahoo股市 RSS | 200、含實際新聞項目 |
| `udn` | 經濟日報 RSS | 200、結構有效，當下回傳 0 則項目（抓到 0 則不視為錯誤） |

中央社、MoneyDJ、鉅亨網當天常見 RSS 路徑回 404，未登記。新增來源前必須先
實測端點確實回傳 RSS 項目，再加進 `DEFAULT_SOURCES` 並補解析測試；不要憑
印象寫死網址。

## 分類

`src/kstock/news/classify.py` 以標題＋摘要的關鍵字計分：金融業、科技業、
基礎民生業（民生必需、零售、食品、公用事業等）。無命中或並列最高分時歸
「未分類」；宏觀詞（通膨、加權指數）刻意不列入，避免總經新聞被誤歸產業。
這是可解釋的規則判定，不是正式產業分類；需要精確產業標籤時應改用正式
產業資料來源。

## 日報格式

- 依分類排序（金融業 → 科技業 → 基礎民生業 → 未分類），每則附原文超連結、
  來源與發佈時間（Asia/Taipei）；來源未提供摘要時明寫「來源未提供摘要」。
- 文末「來源狀況」列出查詢的 feed 與失敗訊息；「參考／查詢文章」列出全部
  收錄新聞的超連結。
