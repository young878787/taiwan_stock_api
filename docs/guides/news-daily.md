# 每日台股新聞日報（操作指南）

角色規範（職責、流程、客觀原則、分類規則）以
[news-daily-role.md](news-daily-role.md) 為準；本文件只記指令、來源實測與
排程準備。`src/kstock/news/` 從公開 RSS 抓取當日新聞，依產業分類產生
Markdown 日報。不使用付費牆內容、不登入、不改寫來源文字；摘要取 RSS
原文（去除 HTML），無法判定的項目歸入「未分類」。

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
  單一來源失敗只記入日報「當日總覽」的來源狀況，其他來源照常；全部來源
  失敗時不覆寫既有日報並以 exit code 1 結束。
- 測試全部離線（`httpx.MockTransport`），見 `tests/news/`。

## 來源

只登記實測過、能實際收錄新聞項目的公開端點（2026-12-23 實測）：

| id | 來源 | 實測結果 |
|---|---|---|
| `yahoo` | Yahoo股市 RSS | 200、含實際新聞項目 |

經濟日報 `money.udn.com/rssfeed/news/1`~`20` 皆回傳 760 位元組的空 channel
模板（0 則項目），不是解析或日期過濾問題，2026-12-23 已移除登記。其他
候選來源實測結果：中央社、MoneyDJ、鉅亨網常見 RSS 路徑回 404；Google
News RSS 有項目但連結是聚合轉址而非原文；`udn.com/rssfeed/news/2` 僅有
1970 年佔位項目；`tw.news.yahoo.com/rss` 是綜合新聞而非財經。新增來源前
必須先實測端點確實回傳 RSS 項目且連結為原文，再加進 `DEFAULT_SOURCES`
並補解析測試；不要憑印象寫死網址。

## 分類

規則與邊界見 [news-daily-role.md](news-daily-role.md)「產業分類規則」；
實作在 `src/kstock/news/classify.py`（標題＋摘要關鍵字計分，無命中或
並列最高分歸「未分類」），改規則必須補 `tests/news/` 測試。

## 日報格式

標題（含日期）→「當日總覽」（收錄數、分類分布、來源狀況，只做事實脈絡）
→ 金融業、科技業、基礎民生業、未分類四節（空分類顯示「當日無收錄新聞。」；
每則附原文超連結、來源、發布時間與「引用：[n]」，摘要為來源原文，未提供
時明寫「來源未提供摘要」）→ 文末最後一節「參考／查詢文章」（編號與內文
引用對應，含標題、來源、發布時間、URL，筆數與內文連結相等）。

## 排程（準備中，未啟用）

選定本機 systemd timer（專案已有 `deploy/` systemd 範本慣例；GitHub
Actions 需雲端寫入權限與機器人提交，不適合直接寫 repo 內日報）：

- 範本：`deploy/kstock-news-daily.service`、`deploy/kstock-news-daily.timer`
  （每日 09:30 Asia/Taipei，`Persistent=true` 補跑；oneshot 不重啟）。
- 冪等與失敗原則：同日重跑覆寫同一檔案；全部來源失敗時 CLI 回傳 1 且
  不覆寫既有日報，systemd 記為本次失敗。
- **尚未啟用**：啟用前需老闆確認執行時間、是否只在交易日執行、以及
  是否要自動提交 git。啟用步驟（需 sudo，撰寫時未執行）：

```bash
# 把 @KSTOCK_USER@、@KSTOCK_ROOT@ 換成實際值後安裝（比照 operations.md §2.2）
sudo systemctl daemon-reload
sudo systemctl enable --now kstock-news-daily.timer
systemctl list-timers kstock-news-daily.timer
```
