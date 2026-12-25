# 流程：開啟一檔標的

流程檔，箭頭＝執行順序。入口是 `web/src/ui/services.ts` 的 `openSymbol`。

## H. 開啟一檔標的

階段：瀏覽器主執行緒的非同步流程，會連網與讀寫 IndexedDB；換到下一檔時，前一次載入會被取消。

![開啟一檔標的](images/frontend_open_symbol-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Open["openSymbol<br/>ui/services.ts"]
  Load["chart.open → loader.load<br/>ui/workspace/controller.ts<br/>data/loader.ts"]
  Meta[["GET /symbols/{symbol}/meta<br/>帶上次的 ETag"]]
  Reply{"後端回應？"}
  SignIn["❌ 登入失效，回登入畫面"]
  Missing["❌ 沒有這檔的資料"]
  Cached{"IndexedDB<br/>有舊的 meta？"}
  Fail["❌ 無法載入，可重試"]
  Offline["⚠️ 用快取顯示，標示離線"]
  Part["先取近期 tail，再取歷史 hist"]
  Hit{"IndexedDB<br/>有這個分塊？"}
  Chunk[["GET /serve/bars/daily/*.kbr<br/>server/static/chunks.py"]]
  Decode["解碼並核對大小、列數<br/>data/kbr1.ts"]
  Draw["併入今天的盤中行情後畫圖<br/>chart/kline/adapter.ts<br/>tail 到就先畫，hist 到再補滿"]
  Extra["✅ 計算指標、讀取線條<br/>chart/kline/indicator_layer.ts<br/>chart/model/drawing/store.ts"]

  Open --> Load
  Load --> Meta
  Meta --> Reply
  Reply -- "401" --> SignIn
  Reply -- "404" --> Missing
  Reply -- "連不上或 5xx" --> Cached
  Reply -- "200 或 304" --> Part
  Cached -- "沒有" --> Fail
  Cached -- "有" --> Offline
  Offline --> Part
  Part --> Hit
  Hit -- "沒有" --> Chunk
  Hit -- "有" --> Decode
  Chunk --> Decode
  Decode --> Draw
  Draw --> Extra
```

</details>

- 分塊檔名帶內容雜湊，內容變了檔名就變，所以可以永久快取；是否有新資料只看 meta。
- IndexedDB 的行情快取不分使用者（內容是盤後行情）；連不上伺服器時，以上次登入者的身分離線開啟。
- 後端資料更新後（`data_version` 改變），`ui/state/status.ts` 的輪詢會讓畫面重新載入同一檔。
