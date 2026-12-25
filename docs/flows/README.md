# flows 文件規範

## 檔案表

| 檔名 | 類別 | 內容 | 章節字母 |
|---|---|---|---|
| [environments.md](environments.md) | 結構檔 | 正式版的架構、改前端用的開發伺服器、對照與注意事項 | A、B、C |
| [collector_daily.md](collector_daily.md) | 流程檔 | 盤後採集、品質檢查、服務層重建 | D |
| [api_request.md](api_request.md) | 流程檔 | API 請求的守門、路由與讀寫的資料 | E |
| [intraday_live.md](intraday_live.md) | 流程檔 | 盤中行情：輪詢、推送、收盤後入庫 | F |
| [frontend_modules.md](frontend_modules.md) | 結構檔 | 前端模組，以及「功能 ↔ 前端 ↔ API ↔ 後端 ↔ 資料」對應表 | G |
| [frontend_open_symbol.md](frontend_open_symbol.md) | 流程檔 | 開啟一檔標的：快取、分塊、離線退回 | H |
| [backtest_run.md](backtest_run.md) | 流程檔 | 回測與最佳化：網頁的送出、排隊、計算、取消與逾時；命令列工具 `kbt` | I、J |

下一個可用字母：K

圖例：藍＝步驟或程式、黃菱形＝判斷、灰圓筒＝資料、綠＝外部服務；虛線＝背景或非同步。節點裡的路徑省略 `src/kstock/`（後端）與 `web/src/`（前端檔的圖）。

## 5.1 何時畫圖

- 跨模組、跨執行緒、有退回鏈或守門順序時一定要畫；單一函式內部只寫文字。
- 圖或文字提到的函式、順序、退回鏈、守門一改，**同一個 commit 就更新 flows**。

## 5.2 檔案與章節

- 兩類檔案：**流程檔**（一檔一條入口流程，箭頭＝執行順序）、**結構檔**（例如模組依賴，箭頭意思寫在檔案開頭）。
- `docs/flows/README.md` 放一張檔案表（檔名、類別、內容、用掉的章節字母），寫明**下一個可用字母**。
- 流程檔章節格式 `## <字母>. 標題`；字母在整個 `docs/flows/` 唯一、**只增不改**（別處會寫「見 C.6」）。
- 每節標題後三行內寫 `階段：…`（例如：純函式比對階段、worker 執行緒、背景計時器），讓讀者一眼知道這段能不能碰 IO。
- 有相關 ADR 時寫 `決策見 [NNNN](…)`。

## 5.3 Mermaid

- 只用 `flowchart TD`；跨行程的協定往返才用 `sequenceDiagram`。
- 節點 ID 用 PascalCase、圖內唯一；標籤一律加雙引號、只定義一次；換行用 `<br/>`。
- 形狀固定 4 種：

  | 用途 | 寫法 |
  |---|---|
  | 步驟、函式 | `Id["…"]` |
  | 判斷 | `Id{"…"}` |
  | 佇列、資料庫、清單 | `Id[("…")]` |
  | 外部服務 | `Id[["…"]]` |

- 邊只用 `-->`、`-- "條件" -->`、`-.->`、`-. "條件" .->`；虛線＝跨請求、計時器、背景執行緒。判斷節點的每條出邊都要有條件。不用 `==>`、`---`、`-->|x|`、`&`。
- 守門與信任邊界一定畫成判斷節點；結果節點以 ✅／⚠️／❌／⏭️ 開頭。
- 一張圖最多 20 個節點；不用 `subgraph`、`classDef`、`style`。
- 文字寫成 `模組.名稱` 的識別字必須真的存在（可自動檢查）；數值寫常數名並附目前的值。

## 5.4 圖片

- `images/<檔名>-<第幾張>.png` 由文件裡的 Mermaid 產生，**不手改**；改了圖就重產，和原始碼同一個 commit。
- 樣式在 `images/mermaid.json`。重產一個檔（需要 Chrome 與 Noto Sans CJK TC 字型；要指定既有的 Chrome 時加 `-p <puppeteer 設定檔>`）：

  ```bash
  cd docs/flows && f=environments
  npx -y @mermaid-js/mermaid-cli@12.2.0 -i $f.md -o images/$f.png -c images/mermaid.json --size 1900 -s 2 -j 1
  ```
