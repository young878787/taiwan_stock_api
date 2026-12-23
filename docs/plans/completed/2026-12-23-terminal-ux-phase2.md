# 看盤前端第二期：圖表導覽、指標體驗、台股疊圖與比較、指令面板與可用性

狀態：**已結案（2026-12-23）**：四個工作包程式完成並通過自動化驗收（§9），決策見 [ADR 0011](../../decisions/0011-terminal-ux-phase2.md)。使用者 2026-12-22 授權「提出計劃實作驗收」，2026-12-23 看過後指示結案並合併到 `main`。§7 的 D1～D5 以預設結案，未經逐項確認（D3 加權指數進圖表與比較是最大缺口，建議下一個做）；§9.5 所列項目**結案時仍未驗證**。接續[第一期計畫](2026-12-22-terminal-ui-drawing-upgrade.md)的 P2～P5，**以它們合併後的程式為基準**；下文的「現況」取自 commit `9a29975`，P2～P5 已在做的項目不列入。§7 有 5 項待決定，都有預設做法，不擋開工。

## 0. 問題

第一期補齊版面、繪圖、清單、重播。剩下的差距集中在三處：圖表「怎麼走動」沒有入口也沒有鍵盤；指標只能用下拉選單加、看英文參數名；已入庫的法人與融資券完全沒畫在圖上。

### 0.1 缺口分析

欄位說明：

- **可否做**：在現有契約下。「可」＝不改契約；「加欄」＝契約加選填欄位；「否」＝缺資料或要改核心格式。
- **價值**：對日K 研究型使用者。工作量 S／M／L。順序：**1** 本期必做、**2** 本期做但可先砍、**3** 後續。
- TradingView 簡稱 TV；`[T1]` 等來源代號見 §8。路徑省略 `web/src/`。

#### 圖表互動

| 功能 | TradingView 習慣 | 本專案現況 | 可否做 | 價值 | 量 | 順序 |
|---|---|---|---|---|---|---|
| 座標軸拖曳縮放 | 拖價格軸、時間軸縮放 | 已有，KLineChart 內建（讀 `node_modules/klinecharts/dist` 確認；未在瀏覽器實測）。無提示、無 E2E | 可 | 高 | S | 1（補測試） |
| 雙擊座標軸重設 | 雙擊軸回到自動；Lightweight Charts 4.1 也有 `[L1]`。TV 官方說明頁未找到，未證實 | 價格軸內建；**時間軸雙擊無動作** | 可 | 高 | S | 1 |
| 滾輪、觸控板 | Shift+滾輪左右移、Ctrl+滾輪聚焦縮放 `[T1]` | 垂直滾輪縮放、水平滾輪平移內建；修飾鍵沒有分開處理 | 可 | 中 | S | 2 |
| 鍵盤平移縮放 | ←/→ 一根、Ctrl+←/→ 更遠、Ctrl+↑/↓ 縮放 `[T1]` | `ui/state/keyboard.ts` 沒有；函式庫自帶 Shift+方向鍵且掛在 `document`，未關閉 | 可 | 高 | S | 1 |
| 跳到日期 | Alt+G `[T1][T7]`；可給自訂區間 `[T8]` | 無；`ui/workspace/range_bar.tsx` 只有固定區間 | 可 | 高（查歷史事件必用） | M | 1 |
| 回到最新 | 圖上有導覽鈕（縮放、捲動、重設）`[T3]`；「回到最新」鈕的名稱與位置未證實 | 無；捲到歷史後只能拖回來 | 可 | 高 | S | 1 |
| 重設圖表 | Alt+R `[T1]` | 無 | 可 | 高 | S | 1 |
| 自動縮放開關 | 價格軸選單 Auto `[T4]` | 手動縮放後無法得知也無按鈕可回復 | 可（狀態偵測要 spike） | 高 | M | 1 |
| 反轉座標 | Alt+I `[T1][T14]` | 無；函式庫有 `reverse` | 加欄 | 中 | S | 2 |
| 對數、百分比快捷鍵 | Alt+L、Alt+P `[T1]` | 有按鈕、無快捷鍵 | 可 | 中 | S | 1 |
| 副圖高度 | 拖分隔線 | 可拖（函式庫），但**不保存**，重整即回 100 px（`chart/kline/indicator_layer.ts`） | 加欄 | 高 | S | 1 |
| 副圖收合、最大化 | 雙擊最大化、Ctrl+雙擊收合，右上角有按鈕 `[T1][T3][T5]` | 無 | 加欄 | 高 | M | 1 |
| 副圖排序 | 上移、下移按鈕 `[T3]` | 側欄可改清單順序，但 `indicator_layer.set` 不會移動已存在的副圖 | 可 | 中 | S | 1 |

#### 圖例與指標

| 功能 | TradingView 習慣 | 本專案現況 | 可否做 | 價值 | 量 | 順序 |
|---|---|---|---|---|---|---|
| 新增指標對話框 | `/` 開啟 `[T1]`，搜尋、收藏星號 `[T10]` | `ui/workspace/indicator_panel.tsx` 是一個 `<select>` | 可 | 高 | M | 1 |
| 指標設定對話框 | 雙擊圖例或線；XQ 也是雙擊左上指標名 `[X1]` | 圖例的「設定」只打開側欄，不會定位到該指標（`ui/legend/legend.tsx`） | 可 | 高 | M | 1 |
| 參數中文名 | 有本地化名稱 | `indicators/IndicatorParamsForm.tsx` 直接顯示 `n`、`k_smooth` | 加欄 | 高 | S | 1 |
| 顏色、粗細、線型 | 樣式分頁 | 契約有顏色欄、**沒有 UI**；粗細與線型連欄位都沒有 | 加欄 | 高（多條均線分不清） | M | 1 |
| 即時預覽與取消 | 改了立即反映、可取消 | 改參數即存檔，沒有取消 | 可 | 中 | M | 1 |
| 指標樣版 | 存一組指標套到別張圖 `[T9]` | 只能複製整個版面 | 內建可；自訂跨裝置要新端點 | 高 | M | 1（自訂先存本機） |
| 更多指標 | 內建百種以上（數字未查證）；三竹 24 個 `[X2]` | 7 個（`contracts/indicators.json`） | 可（照契約流程） | 高 | L | 1（5 個） |

#### 台股特有

| 功能 | 業界習慣 | 本專案現況 | 可否做 | 價值 | 量 | 順序 |
|---|---|---|---|---|---|---|
| 三大法人副圖 | 三竹、玩股網、Goodinfo 都有 `[X2][X3][X5]` | 端點 `/api/v2/chips` 與 `data/api.ts` 的 `getChips` 都在，**圖上沒用** | 加欄（存開關） | **很高** | M | 1 |
| 融資融券、券資比 | 同上 | 同上 | 加欄 | **很高** | M | 1 |
| 均線組 5/10/20/60/120/240 | 玩股網日線預設 `[X4]` | 要手動加 6 次 | 可 | 高 | S | 1 |
| 除權息標記 | 設定→事件可開股利、分割 `[T11]` | 圖例有當日標籤、圖上無標記。444 檔的 `adjust_events` **目前全空** | 可 | 高 | M | 1（先做好，等資料） |
| 處置、注意股 | 證交所有公告頁 `[X6]` | 正本無此表、無端點、無採集工作 | **否** | 高（流動性） | L | 3，§7 D4 |

#### 比較、多圖、資料

| 功能 | TradingView 習慣 | 本專案現況 | 可否做 | 價值 | 量 | 順序 |
|---|---|---|---|---|---|---|
| 比較疊圖 | 同 % 座標，以可見第一根為 0%，捲動即更新 `[T6]` | 無 | 加欄；畫法要 spike | 高（相對強弱） | L | 1 |
| 與加權指數比 | 同上 | 契約代碼格式不容許 `TAIEX`；資料也未入庫 | **否** | 很高 | L | 3，§7 D3 |
| 多圖分割、同步十字線 | 版面選單，同步標的／週期／十字線 `[T2]` | `services.ts` 只有一個圖表控制器；繪圖、鍵盤、圖例都假設單圖 | 加欄 | 中高 | L | 3 |
| 資料視窗 | 側欄或浮動視窗 `[T2][T12]` | 只有圖例一行 | 可 | 高 | S | 1 |
| 匯出 CSV | 付費功能（方案未查證）；Goodinfo 免費匯出（僅搜尋摘要）`[X5]` | 無 | 可 | **很高**（研究） | S | 1 |
| 圖片到剪貼簿 | 截圖選單：下載、複製 `[T13]` | 只能下載（`ui/services.ts` `saveSnapshot`） | 可；需 HTTPS 或 localhost `[M1]` | 中 | S | 1 |

#### 外殼與可用性

| 功能 | TradingView 習慣 | 本專案現況 | 可否做 | 價值 | 量 | 順序 |
|---|---|---|---|---|---|---|
| 直接打字換標的 | 打字即搜尋 `[T1]` | 要先按 `/` 或點搜尋框 | 可 | 高 | M | 1 |
| 輸入 1D／1W 換週期 | 數字或 `,` 開週期輸入 `[T1]` | 只有按鈕 | 可（台股代碼也是數字，見 §1.5） | 中 | S | 1 |
| 指令面板 | Ctrl+K 快速搜尋功能 `[T1]` | 無 | 可 | 高 | M | 1 |
| 快捷鍵說明 | 說明對話框 | P2 正在做繪圖部分（`?` 開啟）；本期把新按鍵併進去 | 可 | 中 | S | 1 |
| 提示 | 滑過顯示名稱與按鍵 | 原生 `title`，延遲長、觸控看不到 | 可 | 低 | M | 3 |
| 首次引導 | 新手教學（未證實） | 無 | 可 | 低 | S | 2 |
| 空狀態 | — | 自選、指標為空時只有空白或一行字 | 可 | 中 | S | 1 |
| 骨架載入 | — | `ui/workspace/chart_area.tsx` 只有「載入中 2330…」文字 | 可 | 中 | S | 1 |
| 錯誤狀態 | — | 有訊息與「重試」；不分離線、找不到、尚無資料 | 可 | 中 | S | 1 |
| 鍵盤無障礙 | Alt+Z 鍵盤導覽 `[T1]` | 有 `:focus-visible`；無對話框元件、焦點不會鎖住；通知不朗讀 | 可 | 中 | M | 1（對話框、通知） |
| 對比 | — | 有單元測試（`tests/unit/ui/ui_tokens.test.ts`） | — | — | — | 已有 |
| 減少動態 | — | `styles/` 無 `prefers-reduced-motion` | 可 | 低 | S | 1 |
| 深淺色 | 兩色可切 | 已有；不跨裝置 | — | — | — | 已有 |
| 手機觸控 | 長按看數值、雙指縮放 `[T15]` | 函式庫內建（未在實機驗）；按鈕偏小 | 可 | 中 | M | 2 |
| 設定同步 | 帳號同步 | 版面、自選、線條同步；主題與收藏不同步（`ui/state/session.ts`） | 要新表 | 中 | M | 3，§7 D2 |
| 效能指標 | SiMahfud 分支有面板 `[K2]` | 有 E2E 量測，畫面沒有 | 可 | 低 | S | 3 |
| PWA、離線 | — | K 棒已快取在 IndexedDB 並標「離線快取」；頁面本身離線開不了 | 可；需 HTTPS | 低 | M | 3 |

### 0.2 資料現況（2026-12-22 唯讀查詢）

- 有服務資料的標的 444 檔，全是上市股；**沒有上櫃、沒有現存 ETF、沒有指數**。比較對象只能從中選。
- 三大法人 300 檔、融資券 298 檔，2021-01-04 起；三大法人到 12-17，融資券到 12-16。其餘標的必須顯示「無資料」。
- 除權息事件表未入庫，因此前復權目前與原始價相同。畫面不得讓人誤以為「這檔沒有除權息」。

## 1. 設計

### 1.1 範圍

| 工作包 | 一句話 | 量 |
|---|---|---|
| S0 介面定稿 | 契約、`ChartPort`、共用檔的接點一次改完，讓四包不碰同一檔 | M |
| W1 導覽與副圖 | 鍵盤、跳日期、回到最新、重設、自動、反轉、副圖按鈕與高度保存 | M |
| W2 指標 | 對話框、設定、樣版、5 個新指標 | L |
| W3 台股疊圖與比較 | 三大法人、融資券、除權息標記、比較 | L |
| W4 外殼 | 指令面板、資料視窗、匯出、骨架與空狀態、無障礙、手機 | L |

不在範圍：第一期 P2～P5 的項目；多圖分割；PWA；設定跨裝置同步；加權指數；處置與注意股；分K、盤中、下單、新聞、快訊、型態工具、成交量分布、重播損益（後者見 §6）。

共通規則：

- **重播中**（第一期 §1.6）：本期所有新資料一律截到重播日 T（含）。實作放在圖表模組內，介面層不必自己截。
- **Esc 順序**：對話框或浮層 → 取消繪圖或取消選取 → 還原最大化的副圖 → 手機抽屜。一次只做一層。
- 快捷鍵只在看盤頁、沒有對話框、不在輸入框、不在組字時有效。Alt 組合看實體鍵 `code`（沿用 P2 的作法）。
- 缺值一律顯示「—」，不補 0、不沿用前一日。

### 1.2 W1 導覽與副圖

**快捷鍵**

| 鍵 | 動作 |
|---|---|
| `←`／`→` | 往舊／往新移 1 根。重播中由重播接手（進退一根） |
| `Ctrl+←`／`Ctrl+→` | 移動半個畫面（可見根數的一半，至少 1 根） |
| `Ctrl+↑`／`Ctrl+↓` | 放大／縮小，每次 K 棒寬 ×1.2 或 ÷1.2，以畫面右緣那根為固定點 |
| `End`／`Home` | 回到最新／到最早一根 |
| `Alt+R` | 重設圖表 |
| `Alt+G` | 跳到日期 |
| `Alt+I`／`Alt+L`／`Alt+P` | 反轉／對數／百分比；再按一次回到不反轉／線性 |

- Mac 上 `Ctrl` 對應 `⌘`，`⌘+←/→` 要 `preventDefault`，避免觸發瀏覽器上一頁。
- 關閉函式庫自帶快捷鍵（`setHotkey({ enabled: false })`），避免在回測頁誤觸。
- 選取線條時方向鍵仍是平移圖表；用方向鍵移動線條列後續。

**滾輪**：維持函式庫行為（垂直＝縮放、水平＝平移）。加 `Shift+滾輪`＝左右平移、`Ctrl+滾輪`＝以游標為中心縮放，並阻止瀏覽器整頁縮放。

**圖上的按鈕**（主圖右下、價格軸左側）：「回到最新」用 `ChevronsRight` 圖示，只在最後一根不在畫面內時出現，`title` 為「回到最新（End）」。點擊以 200 ms 滑回；系統設定減少動態時直接跳。

**跳到日期**：區間列在「全部」右邊加日曆圖示鈕，`Alt+G` 同效。小對話框有兩頁：

| 頁 | 內容 | 行為 |
|---|---|---|
| 日期 | 一個日期欄，預設畫面右緣日期；按鈕「前往」 | 該日置中，K 棒寬不變；十字線停在該根，直到滑鼠移動 |
| 區間 | 起、迄兩個日期欄；按鈕「顯示」 | 縮放到剛好容納該區間 |

- 選到非交易日取其前一個交易日，並通知「2026-02-28 休市，已移到 2026-02-26」。早於第一根或晚於最後一根時夾到頭尾，通知「資料從 2008-01-02 開始」或「資料到 2026-12-17」。
- 週 K、月 K 找包含該日的那一根。起晚於迄時「顯示」停用，欄位下方寫「起日要早於迄日」。
- 區間以最小棒寬（1 px）仍放不下時，照最小棒寬顯示迄日端，通知「區間太長，請改用週 K 或月 K」。
- `Enter` 送出。送出後關閉並把焦點還給圖表。

**重設圖表**：K 棒寬回預設、回到最新、所有座標軸回自動。不改週期、座標類型、反轉、副圖高度、指標與線條。時間軸雙擊只重設水平方向，價格軸雙擊只重設垂直方向。

**自動與反轉**：區間列座標鈕旁加「自動」「反轉」兩個切換鈕。

- 「自動」亮起＝主圖價格軸自動縮放。使用者拖過價格軸後熄滅；按一下恢復並亮起。
- 函式庫沒有公開狀態查詢，**先做 spike**：用價格軸的指標事件加上 `getRange` 前後比對推得。做不到可靠判斷時，改成不顯示狀態的「自動縮放」動作鈕。
- 「反轉」存進版面（`invert_scale`）。反轉時漲跌顏色不變，線條與標記要跟著翻面。

**副圖**：每個副圖右上角、價格軸左側有一組按鈕，滑過副圖或鍵盤聚焦時出現；觸控裝置常駐。

| 按鈕 | `aria-label` | 行為 |
|---|---|---|
| 上移、下移 | 「上移 RSI」「下移 RSI」 | 與相鄰副圖交換，並同步調整版面的指標順序；在最上或最下時停用 |
| 收合、展開 | 「收合 RSI」「展開 RSI」 | 收合後只留圖例那一行（28 px）；保存 |
| 最大化、還原 | 「最大化 RSI」「還原」 | 佔滿圖表區，主圖與其他副圖暫時隱藏；**不保存** |
| 移除 | 「移除 RSI」 | 同圖例的移除 |

- 雙擊副圖空白處＝最大化切換；`Ctrl+雙擊`＝收合切換。雙擊主圖空白處＝主圖最大化切換。雙擊線條仍是開啟線條設定，優先。
- 拖分隔線放開後保存高度，範圍 60～600 px。副圖總高超過圖表區六成時，載入時等比縮小顯示，但不改存檔值。
- 順序規則：指標副圖在上、籌碼副圖在下，各自在組內移動。

**圖例**：雙擊名稱開啟該指標的設定對話框，單擊只選取。主圖指標超過 6 列時，第 7 列起收成「其餘 N 個指標」鈕，展開狀態不保存。

### 1.3 W2 指標

**新增指標對話框**：頂欄「指標」鈕、`/`、側欄「新增指標」三處開啟。寬 640 px，手機全螢幕。

- 上方搜尋框自動聚焦，比對中文名、英文代號、關鍵字，不分大小寫。例：「布林」「boll」「KDJ」「均線」都要找得到。
- 左側分類：收藏、趨勢、動能、波動、量能、籌碼、樣版。右側清單每列為名稱、一行說明、星號。籌碼分類列出 W3 的「三大法人」「融資融券」。
- 點一列就加入並**留在對話框**，可連續加；該列短暫顯示「已加入」。`↑`／`↓` 移動、`Enter` 加入、`Esc` 關閉。
- 滿 20 個時停用所有列，上方顯示「最多 20 個指標」。查無結果顯示「找不到「xxx」」。
- 收藏與自訂樣版存在本機 `localStorage`，畫面註明「存在這台裝置」。

**指標設定對話框**：標題為指標名，內容三段：

| 段 | 內容 |
|---|---|
| 參數 | 中文欄名；數字欄可用方向鍵增減；不合法時欄位下方顯示原因並停用「確定」 |
| 樣式 | 每個輸出一列：顏色（色盤＋自訂色碼）、粗細 1～4、線型（實線、虛線、點線）。柱狀輸出依漲跌上色，不給改 |
| 說明 | 目錄的 `formula`，預設收合 |

- 改動立即反映在圖上，但**按「確定」才存**。「取消」、`Esc`、點外面＝還原。「恢復預設」只改對話框內的值。
- 預覽期間只換圖表收到的指標清單，不呼叫存檔。對話框可拖動標題列，避免蓋住要看的地方。
- 側欄「指標」分頁保留為總覽：排序、顯示、設定、移除；不再內嵌參數欄位。

**樣版**：內建四組，套用＝取代目前的指標，籌碼副圖與比較不動。套用後對話框上方顯示「已套用「均線組」」與「還原」，關閉前可還原。

| 內建樣版 | 內容 |
|---|---|
| 均線組 | SMA 5／10／20／60／120／240＋成交量均線 |
| 台股常用 | SMA 5／20／60、成交量均線、KD(9,3,3)、MACD(12,26,9) |
| 趨勢 | EMA 20／60、布林(20,2)、成交量均線、DMI(14,14) |
| 動能 | SMA 20、成交量均線、RSI(14)、乖離率(20)、威廉(14) |

自訂樣版：「把目前的指標存成樣版」，名稱 1～20 字，同名時詢問是否覆蓋，最多 20 組，可刪除。

**新指標**（先改目錄與參考實作，再重產黃金樣本，最後寫前後端實作）：

| id | 名稱、位置 | 參數 | 公式與邊界 | 暖機 |
|---|---|---|---|---|
| `bias` | 乖離率，副圖 | `n`=20（1～500）、`source`=close | `(source − SMA(n)) / SMA(n) × 100` `[X7]` | `n-1` |
| `wr` | 威廉指標，副圖 | `n`=14（1～200） | `(n 根最高 − 收) / (n 根最高 − n 根最低) × −100`，範圍 −100～0 `[T16]`；最高＝最低時取 −50 | `n-1` |
| `atr` | 真實波幅均值，副圖 | `n`=14（1～200） | `TR = max(高−低, abs(高−昨收), abs(低−昨收))`，首根 `高−低`；首值為前 n 個 TR 平均，之後 `(前值×(n−1)+TR)/n` `[S1]` | `n-1` |
| `dmi` | DMI 趨向指標，副圖；輸出 `plus_di`、`minus_di`、`adx` | `n`=14（1～200）、`adx_smooth`=14（1～200） | 見下 `[S2][T17]` | DI：`n`；ADX：`n+adx_smooth-1` |
| `obv` | 能量潮，副圖 | 無 | 收盤高於昨收加當日量、低於則減、相等不變；**首根為 0** `[S3]` | `0` |

- **DMI**：上移＝今高−昨高，下移＝昨低−今低。`+DM`＝上移（上移 > 下移且 > 0，否則 0），`−DM` 對稱。TR、±DM 從第 2 根起算，以 Wilder 平滑（首值為前 n 個平均，之後同 ATR 遞迴）。`±DI = 平滑±DM / 平滑TR × 100`，平滑 TR 為 0 時取 0。`DX = |+DI − −DI| / (+DI + −DI) × 100`，分母為 0 時取 0。ADX 首值為前 `adx_smooth` 個 DX 平均，之後 Wilder 平滑。
- TV 說明頁只寫「EMA」，沒寫平滑係數；採 Wilder 是依 StockCharts。與 TV 數值是否相同**未證實**。Wilder 平滑受起始點影響，資料起點不同時前段會有差。
- OBV 首根取 0 是本專案的選擇（StockCharts 用首日成交量）。只影響水平位置，不影響走勢。契約單位為股，畫面換算張。
- 乖離率與威廉的「參考線」（±、−20／−80）列後續。
- 目錄加中文欄名後，`chart/model/indicator_rows.ts` 的 `TITLES` 改讀目錄，不再各寫一份。

### 1.4 W3 台股疊圖與比較

**籌碼副圖**：各自最多一個，在指標對話框「籌碼」分類或指令面板開啟。

| 副圖 | 可選序列（預設在前） | 計算（單位股，顯示換算張） | 畫法 |
|---|---|---|---|
| 三大法人 | 合計、外資、投信、自營商 | 買進−賣出；合計為三者相加，任一缺值則合計為缺值 | 柱狀，買超紅、賣超綠 |
| 融資融券 | 融資餘額、融券餘額、券資比 | 券資比＝融券餘額÷融資餘額×100%，融資餘額為 0 時為缺值 | 折線 |

- 副圖圖例：名稱、序列下拉、該日**全部**序列的值（例「合計 +1,234　外資 +1,500　投信 −300　自營商 +34 張」），以及隱藏、移除。副圖按鈕共用 W1。
- 週、月 K：買賣超取桶內加總，餘額與券資比取桶內最後一個有值日。桶內部分缺值時加總有值的日子，圖例標「缺 2 日」。
- 缺值日不畫，折線在缺值處斷開。
- 該檔沒有資料：副圖保留，中央寫「2330 沒有三大法人資料（目前收錄 2021 年起、約 300 檔）」。數字取自回應，不寫死；取不到時只寫前半句。
- 融資融券比日K 晚公布：最後一日沒有值時圖例標「資料至 2026-12-16」。
- 載入失敗：副圖內顯示「載入失敗」與「重試」，不影響主圖。
- 每檔每種只抓一次全期間，記憶體快取最近 10 檔。換標的時取消未完成的請求。

**除權息標記**：在主圖下緣、時間軸上方畫小圓標。

| `kind` | 標記字 | 說明文字 |
|---|---|---|
| `cash_dividend` | 息 | 除息 |
| `stock_dividend` | 權 | 除權 |
| `cash_and_stock` | 權息 | 除權息 |
| `capital_reduction` | 減 | 減資 |
| `split` | 割 | 分割或面額變更 |
| `other` | 他 | 其他調整 |

- 點擊或聚焦後 `Enter` 開小卡：日期、類型、前一日收盤、參考價、差額（參考價−前收，附百分比）。契約沒有股利金額，**差額不得標成「股利」**。
- 週、月 K 標在包含該日的那根；同根多筆合併成一個標記，數字為筆數，卡片全列。標記間距小於 18 px 時只畫圓點。
- 開關在頂欄「圖型」選單下方「顯示除權息標記」，預設開，存版面。
- 除權息表未入庫時（系統狀態的 `tables` 沒有 `adj_event`，或其 `last_date` 為空），開關旁寫「除權息資料尚未入庫」。已入庫而該檔沒有事件時不顯示文字。

**比較**：頂欄「比較」鈕（`GitCompareArrows` 圖示）或指令面板開啟，搜尋介面同搜尋框。

- 最多 3 檔，不能加自己，滿了顯示「最多比較 3 檔」。每檔固定顏色取自色盤中與主標的漲跌色不同的 3 色，可改。
- 加入第一檔時座標自動改為百分比，移除最後一檔時還原成加入前的座標（重整過就回線性）。比較期間切成線性或對數：線改畫在主圖上但不再可比，因此「線性」「對數」停用，`title` 為「比較時只能用百分比座標」。
- **算法**：每檔用與主標的相同的復權與週期。基準日＝畫面最左一根。值＝`收盤 ÷ 基準日收盤 − 1`。捲動或縮放後重算。
- 對齊以主標的交易日為準：比較標的當日沒有成交就不畫點，前後相連。基準日沒有成交時，取基準日以前最近一個有收盤的日子。
- 比較標的上市較晚、基準日以前沒有資料：從它第一個可見的收盤以 0% 起算，圖例標「自 2023-05-02 起」。
- 圖例每檔一列：色塊、代碼、名稱、十字線當日的漲跌幅、隱藏、移除。點名稱切換成主標的。
- 原始價檢視時圖例尾端標「未含息」，`title` 為「除息跳空會算成下跌；改用前復權可避免」。
- 換主標的時比較清單保留；新主標的剛好在清單中時移除那一檔。
- 任一檔載入失敗只影響那一列（「載入失敗・重試」）。
- **spike（W3 第一步）**：以自訂指標把比較標的換算成 `主標的基準收盤 × 比較值`，畫在函式庫的百分比軸上，並把範圍納入自動縮放。通過條件：5,000 根、3 檔拖曳時每幀 ≤ 16 ms，數值與純函式誤差 ≤ 1e-9。**不通過就退回**：改畫在獨立副圖「相對走勢」，主標的與比較標的同列，算法不變。

### 1.5 W4 外殼

**指令面板**：一個輸入框統一處理標的、週期、指令。

| 開啟方式 | 初始內容 |
|---|---|
| `Ctrl+K` | 空白；列出最近看過的 8 檔與常用指令 |
| 直接按 `0`～`9`、`A`～`Z` | 帶入該字元 |
| `,` | 只列週期 |

- TV 把數字留給週期、字母留給標的 `[T1]`。台股代碼是數字，所以合併成一個入口，依內容判斷。
- 判斷順序：完全符合 `d`、`w`、`m`、`1d`、`1w`、`1m`、`1mo`、`日`、`週`、`月` → 週期排第一；代碼或名稱符合 → 標的；指令名稱或關鍵字符合 → 指令。例：`1` 的第一項是代碼 1 開頭的標的，`1w` 的第一項是「切換到週 K」。
- 分組標題「週期」「標的」「指令」，每組最多 8 列。右側顯示快捷鍵。`↑`／`↓` 移動、`Enter` 執行並關閉、`Esc` 關閉。查無結果顯示「找不到「xxx」」。
- 指令涵蓋：新增指標、各樣版、籌碼副圖、比較、跳到日期、重設、座標切換、復權、圖型、截圖、匯出、主題、全螢幕、重播、看盤／回測／系統頁、快捷鍵說明。每個指令呼叫既有服務方法，面板內不寫業務邏輯。
- **`/` 改為開啟指標對話框**（TV 習慣 `[T1]`）；原本的搜尋標的由直接打字與 `Ctrl+K` 取代，頂欄搜尋框保留可點。見 §7 D1。
- `A`～`Z` 只在沒有修飾鍵時觸發。中文輸入法開啟時瀏覽器可能只送出組字事件，此時不攔截，使用者改用 `Ctrl+K`。

**資料視窗**：右側直軌加「資料」分頁（`Table2` 圖示）。

- 顯示十字線那根，移出圖表時顯示最後一根。欄位：日期（週、月 K 顯示起迄）、開、高、低、收、漲跌、漲跌幅、振幅（(高−低)÷基準價）、成交量（張）、成交金額（億元，兩位小數）、各可見指標的輸出、籌碼、比較。
- 數值靠右、等寬數字。每列點一下複製該值，通知「已複製 1,085」。

**匯出 CSV**：截圖鈕改為「匯出」選單：下載圖片（`Alt+S`）、複製圖片、下載 CSV（畫面範圍）、下載 CSV（全部）。

| 項目 | 規格 |
|---|---|
| 編碼 | UTF-8 含 BOM、CRLF，Excel 直接開不亂碼 |
| 欄 | `日期,開,高,低,收,成交量(股),成交金額(元)`，接可見指標（例 `SMA(20)`、`KD(9,3,3) K`）、籌碼（股）、比較標的收盤 |
| 值 | 不加千分位、不四捨五入；缺值留空。成交量一律股，不換算張 |
| 口徑 | 與畫面相同的復權與週期 |
| 檔名 | `2330_1d_原始價_20240102_20261217.csv`；重播中加 `_重播` |

- 複製圖片：不是安全連線時選項停用，`title` 為「需以 HTTPS 或 localhost 開啟」`[M1]`；失敗時通知「無法複製，請改用下載」。
- `fetch` 只能在 `data/` 使用，所以 data URL 轉 Blob 用 `atob`。

**載入、空、錯誤**

| 狀態 | 畫面 |
|---|---|
| 載入 | 超過 150 ms 才出現骨架（座標格線、淡色 K 棒輪廓），避免熱切換閃爍；`role="status"`，朗讀「載入中 2330」 |
| 找不到標的（404） | 「沒有 9999 的資料」＋「搜尋其他標的」 |
| 連不上伺服器且無快取 | 「連不上伺服器」＋「重試」；恢復後自動重載（現有行為） |
| 其他錯誤 | 錯誤訊息＋「重試」 |
| 自選清單空 | 「還沒有自選股」＋「加入 2330」（目前標的） |
| 指標空 | 「還沒有指標」＋「新增指標」「套用均線組」 |
| 線條空 | 「還沒有線條」；說明 `Alt+T` 畫趨勢線 |

**首次提示**：第一次開啟時圖表左下出現小卡，不擋操作：「直接打字換標的」「滾輪縮放、拖曳平移」「按 ? 看全部快捷鍵」，按「知道了」後不再出現（存本機）。E2E 與截圖預設關閉。

**無障礙**

- 共用對話框（S0 提供）：開啟時聚焦第一個欄位、`Tab` 不會跑出去、關閉後焦點回到原處、`aria-modal` 與標題關聯。
- 通知改用 `role="status"`，錯誤用 `role="alert"`。
- 圖表容器加文字摘要：「2330 台積電 日 K，2026-12-17 收 1,085，漲 0.93%」，只在換標的、換週期時更新。
- `prefers-reduced-motion: reduce` 時關閉轉場與平滑捲動。
- 直軌的分頁用方向鍵切換。

**手機**（≤ 760 px）：按鈕點擊區至少 40×40 px；「匯出」「比較」收進「更多」選單；長按出現十字線時，圖例改為固定在頂端一行；兩指縮放、單指平移不得觸發整頁捲動。手機上不做繪圖。

**快捷鍵說明**：沿用 P2 的對話框與清單檔，加入本期按鍵，並改掉 `/` 的說明。

### 1.6 契約變更（全部在 S0 完成）

| 契約 | 變更 | 相容性 |
|---|---|---|
| `contracts/api/layout.schema.json` | 選填：`invert_scale`；`indicators[].line`；`indicators[].pane`；`chips`；`marks`；`compare`（形狀見下） | 相容新增，不升版 |
| `contracts/indicators.schema.json`、`indicators.json` | 選填：`category`（`trend`／`momentum`／`volatility`／`volume`）、`summary`、`keywords[]`、`params[].label`、`outputs[].label`；S0 先補齊現有 7 個 | 相容新增 |
| `src/kstock/userstate/models.py`、指標目錄的回應模型、`openapi.v2.json`、前端型別 | 同步 | — |
| `tests/contracts/test_contract_schemas.py` | 指標集合目前寫死 7 個；由 W2 加上 5 個新 id | — |

```jsonc
// layout 新增的選填欄位
"invert_scale": false,
"indicators": [{ "id": "sma", "params": {"n": 20},
  "line": { "value": { "width": 2, "dash": "dashed" } },     // 鍵＝輸出名；width 1～4 整數
  "pane": { "height": 120, "collapsed": false } }],          // 只對副圖有意義；height 60～600 整數
"chips": [{ "kind": "institutional", "series": "total", "visible": true, "pane": { "height": 100 } }],
  // 最多 2 筆、kind 不重複。institutional: total|foreign|investment_trust|dealer；margin: margin_balance|short_balance|short_ratio
"marks": { "ex_dividend": true },
"compare": [{ "symbol": "2317", "color": "#4c6ef5", "visible": true }]   // 最多 3 筆、symbol 不重複
```

- 不新增端點、資料表、遷移、npm 或 pip 套件，不寫 `data/`。
- **回退限制**：後端模型不接受多餘欄位，讀取時也一樣（`userstate/contract.py` 的 `extra="forbid"`）。存過新欄位後退回舊版，那份版面會讀不出來。部署前備份 `app.sqlite3`。

### 1.7 `ChartPort` 新增（S0 定稿，只加不改）

```ts
export type PaneKey = { kind: "indicator"; index: number } | { kind: "chips"; chips: ChipsKind } | { kind: "main" };

// W1
scrollBars(count: number): void;                       // 正＝往新
zoomBy(factor: number): void;
scrollToLatest(animate: boolean): void;
scrollToEarliest(): void;
goToDate(date: string): { date: string } | null;       // 實際落點
showBetween(from: string, to: string): { fits: boolean } | null;
resetView(): void;
setAutoScale(on: true): void;
setInvertScale(on: boolean): void;
setPaneState(key: PaneKey, state: "normal" | "collapsed" | "maximized"): void;
getViewState(): { atLatest: boolean; autoScale: boolean | null; maximized: PaneKey | null };
onViewState(listener: () => void): Unsubscribe;
onPaneResize(listener: (key: PaneKey, height: number) => void): Unsubscribe;
onPaneActivate(listener: (key: PaneKey, collapse: boolean) => void): Unsubscribe;   // 雙擊空白處
// W3
setChips(items: readonly ChipsPane[]): void;
setCompare(items: readonly CompareSeries[]): void;
setMarks(options: { exDividend: boolean }): void;
onMarkActivate(listener: (events: readonly AdjustEvent[], at: { x: number; y: number }) => void): Unsubscribe;
```

`ChartIndicator` 加選填 `line`、`pane`；`CrosshairInfo` 加選填 `chips`、`compare`，供圖例、資料視窗、CSV 共用；`PaneView` 加選填 `key`、`height`。

### 1.8 檔案配置與所有權

每個資料夾直接底下的 `.ts` 不超過 10 個。`ui/state`（9）、`data`（10）、`chart/model`（7）不再加檔。

| 工作包 | 新增 | 修改（獨占） |
|---|---|---|
| **S0** | `ui/common/dialog.tsx`、`styles/{nav,indicators,extras,command}.css`（空檔並完成匯入）、各包元件與圖層的空殼 | `contracts/`、`docs/design/` §6.3、`src/kstock/userstate/models.py`、`src/kstock/server/models.py`、`openapi.v2.json`、`data/types/`、`chart/port.ts`、`chart/index.ts`、`chart/kline/adapter.ts`、`ui/workspace/controller.ts`、`ui/services.ts`、`ui/app.tsx`、`main.tsx`、`ui/format/labels.ts`、`ui/state/keyboard.ts`、`ui/rail/side_rail.tsx`、`tests/e2e/shell/shell_mock.ts`、`playwright.config.ts` |
| **W1** | `chart/kline/viewport/{navigate,axis,panes}.ts`、`ui/nav/{goto_dialog,nav_buttons,pane_buttons}.tsx`、`ui/nav/goto.ts`、`tests/unit/nav/`、`tests/e2e/terminal/nav.e2e.ts` | `ui/legend/legend.tsx`、`ui/workspace/range_bar.tsx`、`styles/nav.css` |
| **W2** | `ui/indicators/{add_dialog,settings_dialog,style_fields}.tsx`、`ui/indicators/{search,templates,favorites}.ts`、`src/kstock/indicators/{trend,volume}.py`、`web/src/indicators/kernels_extra.ts`、`tests/unit/indicators_ui/`、`tests/e2e/terminal/indicators.e2e.ts` | `contracts/indicators.json`、`contracts/tools/{indicators_ref,gen_fixtures}.py`、`contracts/fixtures/indicators/`、`src/kstock/indicators/`、`web/src/indicators/`、`chart/model/indicator_rows.ts`、`chart/kline/indicator_layer.ts`、`ui/workspace/indicator_panel.tsx`、`styles/indicators.css`、`tests/indicators/`、`tests/unit/indicators/`、`tests/contracts/test_contract_schemas.py` |
| **W3** | `chart/model/extras/{chips,compare,events}.ts`、`chart/kline/extras/{chips_layer,compare_layer,event_layer}.ts`、`ui/extras/{chips_legend,compare_dialog,compare_legend,event_card}.tsx`、`ui/extras/feed.ts`、`tests/unit/extras/`、`tests/e2e/terminal/extras.e2e.ts` | `styles/extras.css` |
| **W4** | `ui/command/palette.tsx`、`ui/command/{parse,commands,recent}.ts`、`ui/data_window/data_window.tsx`、`ui/data_window/csv.ts`、`ui/shell/{skeleton,empty,first_run,export_menu}.tsx`、`ui/shell/clipboard.ts`、`tests/unit/shell/`、`tests/e2e/terminal/command.e2e.ts` | `ui/topbar/`、`ui/workspace/chart_area.tsx`、`ui/watchlist/`、`ui/drawing/drawing_panel.tsx`（只加空狀態）、`ui/drawing/shortcuts.ts`、`styles/{base,workspace,command}.css`、`tests/unit/ui/ui_keyboard.test.ts` |

- 共用檔只由 S0 改。四包發現接點不足時，在回報說明，由合併者補，不自行改。
- 既有 E2E 因本期行為改變而要更新的（例如 `/`），由改變該行為的工作包更新，並在回報列出。`/` 屬 W4；`shell_flows`、`shell_layout` 中用到指標下拉選單的段落屬 W2。
- W3 依賴 W1 的副圖按鈕、W4 依賴 W2 的樣版，都只透過 S0 的介面；S0 的空殼讓各包能單獨編譯與測試。

## 2. 實作步驟

1. **前置**：第一期 P2～P5 合併且全套綠燈 → `git log`、第一期 V3
2. **S0**：改契約與範例、模型、型別 → `uv run --no-sync pytest tests/contracts tests/userstate tests/server`、`uv run python -m kstock.server.openapi --check`
3. **S0**：`ChartPort`、共用檔接點、空殼、對話框 → `pnpm -C web lint && pnpm -C web test && pnpm -C web build`；合併後才開四個 worktree
4. **W1～W4 平行**，各自先做標明的 spike，再做功能 → 各包 §3.1 的指令
5. **依序合併** W1 → W2 → W3 → W4，每次合併跑 `pnpm -C web lint`、`test`、`build`；全部合併後由合併者在 `chart_perf.e2e.ts`、`shell_perf.e2e.ts` 補均線組與 3 檔比較的量測，再跑 V9、V10
6. ADR 0011（`/` 改指標、單一輸入面板、比較的算法、版面選填欄位）；同步 `docs/decisions/README.md`、`ARCHITECTURE.md`、`README.md`、`contracts/README.md` → `uv run --no-sync pytest tests/docs`

時間不夠時的砍法（由先到後）：首次提示 → 反轉座標 → Shift／Ctrl+滾輪 → 手機「更多」選單 → 比較退回獨立副圖。

## 3. 驗收計畫

### 3.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V1 契約（S0） | `uv run --no-sync pytest tests/contracts tests/server tests/userstate` | 0 fail；含新欄位的 valid 範例各一；invalid：比較 4 檔、重複代碼、高度 59、未知籌碼序列、粗細 5；舊版面文件原樣通過並逐欄相同往返 | 修 Schema 或模型 |
| V2 導覽（W1） | `pnpm -C web test nav`、E2E `terminal/nav` | 涵蓋：休市日往前取、頭尾夾住、週月 K 命中桶、區間過長；每個快捷鍵後 `getViewport` 如規格；`Alt+R` 後指標與線條不變；副圖高度與收合重整後保留、最大化不保留；上下移後重整順序相同 | 修程式 |
| V3 指標數值（W2） | `uv run --no-sync pytest tests/indicators tests/contracts`、`pnpm -C web test indicators`、`uv run python contracts/tools/gen_fixtures.py --check` | 5 個新指標前後端與黃金樣本誤差 ≤ 1e-9、null 對 null；平盤、單邊上漲、長度小於暖機三種序列都在樣本內；原 7 個樣本位元組不變 | 修實作，不改樣本遷就 |
| V4 指標介面（W2） | `pnpm -C web test indicators_ui`、E2E `terminal/indicators` | 搜尋「布林」「boll」「KDJ」都有結果；預覽期間版面 `PUT` 為 0 次、取消後圖表參數復原、確定後恰好 1 次；樣版套用與還原 | 修程式 |
| V5 籌碼與除權息（W3） | `pnpm -C web test extras`、E2E `terminal/extras` | 買賣超、合計缺值、券資比除零、週月加總與最後值、缺日標示；事件同根合併；無資料、未入庫、載入失敗三種狀態的文字 | 修程式 |
| V6 比較（W3） | 同上 | 手算樣本 3 檔逐日誤差 ≤ 1e-9；捲動後基準日改變；晚上市與停牌；移除最後一檔後座標還原 | 修程式 |
| V7 外殼（W4） | `pnpm -C web test shell`、E2E `terminal/command` | 輸入 `2330`、`台積`、`1w`、`重設` 的第一項正確；CSV 以 Python `csv` 讀回列數與逐值相同、有 BOM；對話框焦點不外流且關閉後復位；減少動態時無轉場 | 修程式 |
| V8 檢查會咬人 | 分別暫時：把籌碼的重播截斷拿掉；把比較基準日固定成第一根；把取消還原拿掉。各跑一次後還原 | 三次都 FAIL；還原後 PASS，`git diff` 無暫改 | 修測試 |
| V9 全套 | `uv run pytest`、`docs/guides/hard-boundaries.md` 的 lint 全套、`pnpm -C web lint`、`test`、`build`、`test:e2e` | 0 failed、0 違規；首屏 JS+CSS gzip ≤ 200 KB（2026-12-22 本機既有 `web/dist` 為 83.78 KB） | 修到通過，不放寬 |
| V10 效能 | `pnpm -C web test:e2e`（效能專案） | 冷啟動 ≤ 1,000 ms、冷切換 ≤ 300 ms、熱切換 ≤ 150 ms；5,000 根＋均線組 6 條重算 ≤ 16 ms；3 檔比較拖曳 60 fps | 先量測找瓶頸 |
| V11 重播不偷看 | `pnpm -C web test extras shell` | 改動 T 之後的籌碼、比較標的、除權息，圖例、資料視窗、CSV 輸出逐值不變 | 修程式 |

### 3.2 真實環境

| 項目 | 操作 | 通過標準 | 失敗時 |
|---|---|---|---|
| R1 舊版面可讀 | 用 `app.sqlite3` **副本**啟動新版 | 每份版面讀取成功，內容與升級前逐欄相同 | 停下回報，不動正本 |
| R2 籌碼數字 | 2330 最近 5 個交易日，與證交所網站的法人買賣超、融資融券餘額比對 | 四捨五入到張後相同 | 停下查欄位口徑 |
| R3 沒有籌碼的標的 | 開一檔不在 300 檔內的標的 | 顯示無資料說明，主圖正常 | 修程式 |
| R4 剪貼簿 | 從區網網址與 localhost 各開一次 | 能複製，或選項停用並說明原因 | 修判斷 |

### 3.3 人工（使用者判斷）

每包回報時附 1920 與 1280、深淺色的截圖（W4 另附 390 手機），由執行者先自行看過。

| 項目 | 看什麼 | 通過標準 |
|---|---|---|
| H1（W1） | 副圖按鈕不擋圖例與價格；「回到最新」位置；收合後副圖圖例可讀；反轉座標 | 使用者接受或指定調整 |
| H2（W2） | 對話框分類與留白；6 條均線在深淺色都分得出來；設定對話框不蓋住主要走勢 | 同上 |
| H3（W3） | 籌碼柱在深淺色的紅綠；除權息標記不壓到量柱；比較線與 K 棒的主從 | 同上 |
| H4（W4） | 指令面板的排序是否順手；骨架不閃；手機單手可操作 | 同上 |
| H5 整體 | 照 [操作驗收清單](2026-12-23-terminal-ux-checklist.md) 逐條操作 | 未通過的逐條決定修或接受 |

### 3.4 不在本次範圍

- 新指標與 TradingView 數值逐位相同：對方起始點與平滑係數未公開到可比對的程度。
- 前復權與除權息標記的真實資料：表未入庫，只以假資料驗證。入庫後要補驗。
- 手機實機手感：本期只驗瀏覽器模擬的觸控。

## 4. 風險與假設

- **比較疊圖與「自動」狀態**依賴函式庫未明文支援的行為，都有退路（§1.2、§1.4）。
- **P2～P5 尚未合併**，它們的實際檔案可能與本文假設不同；S0 開工時先對一次所有權表。目前已知 P2 改了 `keyboard.ts` 並新增 `ui/drawing/shortcuts.ts`。
- `Alt+F` 等組合在部分瀏覽器會打開選單，屬 P2 既有選擇；本期的 `Alt` 組合要在 Chrome 與 Firefox 各驗一次。`Ctrl+K` 在 Firefox 是搜尋列，要確認攔截有效（未證實）。
- 版面整份儲存、後寫者勝。兩台裝置同時改版面會互蓋，屬既有行為，本期不處理；副圖高度會讓儲存變頻繁，所以只在拖放結束時存。
- 籌碼單次抓全期間約 1,450 列，資料量小；未來補到 18 年後要重新量測。
- 新增中文文案會多載字型分片：首屏字型 ≤ 800 KB 由 `shell_layout.e2e.ts` 把關，對話框文字不應在首屏出現。
- W2 最重。若落後，先交付對話框、設定、樣版與 `bias`、`wr`、`obv`；`atr`、`dmi` 可延後，此時「趨勢」樣版去掉 DMI。

## 5. 後續

| 項目 | 為什麼不在本期 |
|---|---|
| 多圖分割與同步十字線 | 控制器、鍵盤、圖例、重播、線條同步都要改成多實例，單獨一期 |
| 設定、收藏、樣版跨裝置同步 | 要在 `app.sqlite3` 加表（D2） |
| PWA 與離線開啟 | 需要 HTTPS；快取策略會與版本更新互相影響 |
| 價格軸右鍵選單、指標參考線、自訂提示框、方向鍵移動線條、效能面板 | 價值較低或已有替代操作 |

## 6. 已決定不做、但值得重議

不排入，只列理由：

- **收盤後價格警示**：原本隨「快訊」排除。但後端已有告警通道，用日K 收盤判斷不需要盤中資料，對追蹤型使用者價值高。
- **錨定 VWAP**（批次 C 之一）：官方成交金額÷股數即可正確計算，不屬於估算。
- **重播損益統計**：需先訂成交假設（t 收盤或 t+1 開盤）與成本，建議放在回測頁。
- **成交量分布**：維持不做。日K 只能假設量在高低價間均勻分布，容易誤導。

## 7. 待決定（未決定前採預設）

| # | 問題 | 預設 |
|---|---|---|
| D1 | `/` 由「搜尋標的」改為「指標」？ | 改，貼近 TradingView；搜尋改用直接打字或 `Ctrl+K` |
| D2 | 設定跨裝置同步要在 `app.sqlite3` 加一張表（遷移 v3，需備份） | 本期不做，存本機並註明 |
| D3 | 加權指數要進圖表與比較？需放寬全系統的代碼格式，且等指數日K 入庫 | 本期不做；這是比較功能最大的缺口，建議下一個優先 |
| D4 | 採集注意與處置股？要新表、採集工作、端點 | 本期不做；官方公告頁存在，端點格式未實測 |
| D5 | 對外或區網是否一律 HTTPS？影響複製圖片與日後 PWA | 維持現狀，不支援時停用並說明 |

## 8. 來源

查閱日 2026-12-22。

| 代號 | 內容 | URL |
|---|---|---|
| T1 | 快捷鍵（官方圖表庫文件） | https://www.tradingview.com/charting-library-docs/latest/configuration/Shortcuts |
| T2 | Supercharts 總覽 | https://www.tradingview.com/support/solutions/43000746464 |
| T3 | Supercharts 設定、副圖按鈕、導覽鈕 | https://tradingview.com/support/solutions/43000748166-how-to-configure-your-supercharts |
| T4 | 價格座標選單 | https://www.tradingview.com/charting-library-docs/latest/ui_elements/Price-Scale/ |
| T5 | 收合副圖 | https://www.tradingview.com/support/solutions/43000665813-how-to-collapse-separate-panes/ |
| T6 | 比較工具 | https://www.tradingview.com/support/solutions/43000543053-how-to-use-the-compare-tool/ |
| T7 | 跳到日期 | https://in.tradingview.com/support/solutions/43000482911 |
| T8 | 自訂區間 | https://www.tradingview.com/blog/en/customizable-date-range-charts-26355 |
| T9 | 指標樣版 | https://www.tradingview.com/support/solutions/43000543048-what-are-indicator-templates/ |
| T10 | 收藏 | https://ru.tradingview.com/support/solutions/43000662392/ |
| T11 | 圖上的事件 | https://in.tradingview.com/support/solutions/43000494799 |
| T12 | 浮動資料視窗 | https://www.tradingview.com/blog/en/floating-data-window-under-your-cursor-52715 |
| T13 | 截圖選單 | https://in.tradingview.com/support/solutions/43000482537-how-to-share-a-snapshot/ |
| T14 | 反轉座標 | https://www.tradingview.com/support/solutions/43000542381-how-to-invert-the-price-scale/ |
| T15 | 手機長按看數值 | https://in.tradingview.com/support/solutions/43000502564 |
| T16 | 威廉指標公式（取自搜尋摘要） | https://www.tradingview.com/support/solutions/43000501985-williams-r-r/ |
| T17 | DMI 公式與預設 14 | https://www.tradingview.com/support/solutions/43000502250-directional-movement-dmi/ |
| L1 | Lightweight Charts 版本紀錄 | https://tradingview.github.io/lightweight-charts/docs/release-notes |
| K1 | KLineChart Pro（指標對話框、設定、截圖、標的搜尋等元件） | https://github.com/klinecharts/pro |
| K2 | 社群分支：比較、重播、十字線同步、無障礙對話框 | https://github.com/SiMahfud/klinechartpro |
| O1 | OpenBB 的圖表元件（嵌入 TradingView） | https://docs.openbb.co/workspace/developers/widget-types/tradingview-charts |
| S1 | ATR | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/average-true-range-atr |
| S2 | ADX／DMI（Wilder 平滑） | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/average-directional-index-adx |
| S3 | OBV | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/on-balance-volume-obv |
| X1 | XQ 技術分析操作 | https://www.xq.com.tw/learn/beginner/technical01/ |
| X2 | 三竹股市 | https://apps.apple.com/tw/app/%E4%B8%89%E7%AB%B9%E8%82%A1%E5%B8%82-%E5%8F%B0%E8%82%A1%E9%81%B8%E8%82%A1%E8%88%87%E8%82%A1%E7%A5%A8%E5%A0%B1%E5%83%B9%E5%88%86%E6%9E%90/id352743563 |
| X3 | 玩股網 App（法人對照圖取自搜尋摘要，未完全證實） | https://apps.apple.com/tw/app/%E7%8E%A9%E8%82%A1%E7%B6%B2/id6636467439 |
| X4 | 玩股網均線預設 | https://www.wantgoo.com/blog/98845/post/120 |
| X5 | Goodinfo（頁面拒絕抓取，僅搜尋摘要） | https://goodinfo.tw/tw/ShowK_Chart.asp |
| X6 | 證交所處置有價證券公告 | https://www.twse.com.tw/announcement/punish?response=html |
| X7 | 乖離率、威廉指標定義 | https://n.yam.com/Article/20141118692223 |
| M1 | 剪貼簿寫入需安全連線 | https://developer.mozilla.org/en-US/docs/Web/API/Clipboard/write |

## 9. 實作結果

### 9.1 自動化

量測於 2026-12-23，四包合併後的分支；機器同時在跑全市場回補。

| 項目 | 結果 |
|---|---|
| V1～V7、V11 | 對應的 pytest、Vitest、E2E 全過；比較誤差 ≤ 1e-9；重播的籌碼、比較、除權息逐像素比對相同 |
| V8 會咬人 | 在合併版上重做：籌碼不截斷 1 failed、比較基準固定第一根 2 failed、取消不還原 2 failed；還原後 20 passed，無暫改 |
| V9 全套 | pytest 2,556、Vitest 807、完整 E2E（含效能）190，全部通過；web lint、專案 lint、個人 lint 0 違規；首屏 JS+CSS gzip 141 KB（上限 200） |
| V10 效能 | 中位數：冷啟動 144 ms、冷切換 55 ms、熱切換 41 ms；均線組 6 條重算 7.7 ms；均線組＋3 檔比較拖曳平均 60 fps。**未達 16 ms 的長尾**：重播前進一根 p95 17.3 ms；閒置後改 1 個指標中位 16.4 ms（省電降頻） |

重現：`pnpm -C web test:e2e`（效能數字印在 `[perf]` 行）。

### 9.2 真實環境

| 項目 | 結果 |
|---|---|
| R1 舊版面 | 正本**副本**由 v1 升到 v2，1 份版面、1 份觀察清單逐欄相同；正本未動 |
| R2 籌碼數字 | 2330 對證交所 T86、MI_MARGN：融資券 5 日（12-10～12-16）全部相同；法人 4 日相同，**12-17 投信我們 469 張、證交所現在 481 張**。該檔最後寫入是 12-17 20:40，推測是交易所事後更正，手上沒有當晚的官方原始回應可證實。屬資料更新，不是顯示問題 |
| R3 沒有籌碼 | 1262 綠悅-KY：副圖寫明沒有資料，主圖正常 |
| R4 剪貼簿 | localhost 複製成功（`image/png`）；非安全網址停用並說明原因，畫線與存檔正常 |
| 操作清單 | [58 條](2026-12-23-terminal-ux-checklist.md)全部通過（瀏覽器自動操作） |

### 9.3 驗收時發現並修掉的問題

- 圖上標籤的字比底框寬：頁面的等寬數字會套到畫布，量字寬用的離屏畫布不會。
- 比較線重整後變虛線：沿用了函式庫畫最新價虛線的設定。
- 切換深淺色後，圖例數值要等滑鼠移動才換色。
- 手機上副圖按鈕常駐，蓋住半個副圖：改成點到該副圖才出現。
- 手機上除權息標記只有 18×16 px：可點範圍放大到 40 px（標記擠在一起時不放大）。
- 「趨勢」「動能」樣版沒有成交量均線，套用後量柱消失：四組都補上。
- 合併後兩顆按鈕同名、手機圖例按鈕太小、移除指標後其他線換色：見 9.4。

### 9.4 與計畫不同

- 版面多一個選填欄位 `indicators[].color_index`：移除或換序時記住原本的預設色，其他線不換色。
- ATR 預設用 Wilder 平滑（同 TradingView，也與 DMI 一致）；`sma` 保留為選項（同 XQ）。
- 百分比座標改用自訂軸：函式庫內建的基準不是「看得到的最左一根」。
- 頂欄按鈕叫「指標」，側欄叫「新增指標」。手機圖例不可點，操作在側欄；手機頂欄不放比較，在「更多」選單。
- 副圖最大化不存進版面。
- 跳到日期：週末寫「休市」，平日沒有 K 棒寫「沒有交易」（可能是停牌，不猜）。
- 收藏與自訂樣版只存在這台裝置（D2）。

### 9.5 未驗證

- H1～H5 人工判斷；手機實機、Safari、Firefox（`Ctrl+K` 與 `Alt` 組合）、真實中文輸入法。
- 除權息標記在正本服務檔重建後才會出現，目前只在隔離目錄驗過。
