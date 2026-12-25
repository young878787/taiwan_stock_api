# 0007 WP0 契約定案：參考實作獨立、API 以 Schema 為規格、v1 只做多

- 狀態：採用（落實 [0004](0004-trading-terminal-architecture.md) 第 6、7、8 條的契約；第 6 條為暫定假設，延長案三讀後依結果修正成本表）；第 7 條的適用範圍被 [0016](0016-backtest-v2.md) 修改（`engine.py` 只給 qlab）
- 日期：2026-12-21
- 來源：使用者 2026-12-21「詳細先實作契約定案，有問題即時提出」；同日回覆：jsonschema 加入 dev 群組、回測引擎成本與 Sharpe 現在就修、StrategySpec v1 只做多

## 背景

ADR 0004 規定多 agent 平行實作前先定契約（設計文件 §6），但 §6 只列了檔名。實作 WP0 時需要決定：前後端雙實作（指標、KBR1）要拿什麼當「標準答案」；API 回應格式在 WP-D 寫出程式之前要怎麼鎖定；回測與成本的口徑要細到什麼程度。

實作時另外發現：
- `kstock/backtest/engine.py` 沒有扣賣出證交稅，預設來回成本只有 0.285%；Sharpe 只取非零報酬日，會高估。D8 規定回測用這支引擎執行，口徑必須先對齊 AGENTS。
- instrument 表裡有 ETN（48 檔）與受益證券（8 檔）；特別股 `2882B` 國泰金乙特的代碼尾碼也是 B，只看尾碼會被誤判為債券 ETF。

## 決定

1. **黃金樣本由獨立的參考實作產生**：`contracts/tools/`（只用標準庫、逐根迴圈、寫法逐條對應定義）產生 KBR1 位元組、指標、復權三組樣本，`gen_fixtures.py --check` 可逐位元組重產。正式實作（WP-B、WP-C、WP-F1、WP-F2）不得 import 參考實作（HB-14），否則互測就變成自己比自己。理由：前後端各寫一份，需要第三份「照定義直譯」的程式當裁判，而且裁判不能被任何一方共用。
2. **API 回應以手寫 JSON Schema 為規格**（`contracts/api/`，附 `valid_*`／`invalid_*` 範例）；`openapi.v2.json` 仍由 WP-D 從程式產生，WP-D 須以測試證明回應符合 Schema。理由：OpenAPI 是實作的產物，WP-D 完成前前端（WP-F1）就要開工，需要一份先存在、可驗證的規格。
3. **指標定義釘死到可重現的程度**：暖機期以參數運算式表示（例：MACD signal 第一個值在索引 `slow+signal-2`）、輸入不得含缺值（遇到即報錯）、容許誤差為 `|a−b| ≤ 1e-9·max(1,|b|)`；邊界值也一併定義（RSI 在 avg_loss=0 時，有漲回 100、全平回 50；KD 在區間為 0 時 RSV=50）。
4. **StrategySpec v1 只做多**（`direction` 固定 `long_only`）、訊號為 1 時全額持有；執行時點、復權口徑與基準固定不開放設定，結果裡照列。理由：使用者決定；放空涉及借券成本與融券強制回補，v1 不建模。
5. **成本類別擴充為 stock／etf／etn／bond_etf（另有 day_trade_stock 備查）**，依 instrument 表 `industry` 判定，代碼尾碼 B 只在 ETF 內才判為債券 ETF；受益證券的稅率查不到權威來源，暫以股票稅率計（保守）。
6. **債券 ETF 2027-01-01 起暫以恢復課徵 0.1% 計**（`status: pending_legislation`）。理由：延長停徵案到 2026-12-21 為止只查到行政院通過、財委會初審，查不到三讀；以高估成本為保守方向。三讀後改為 0、標 `enacted`。
7. **kstock 回測引擎對齊 AGENTS**：新增 `tax_rate`（預設 0.3%，只在部位減少時扣）；波動度與 Sharpe 改用全部交易日。qlab 已把稅攤入手續費，改為明確傳 `tax_rate=0`，以真實資料比對，報告不變。

## 後果

- 新增 HB-14（`rule:contract-tools-not-imported`）與 HB-15（`test:tests/contracts/`：Schema 合法、範例對錯分明、樣本可重產、設計文件 §6.3 與契約檔一致、引擎預設成本＝成本表股票類別）。
- 改契約要重跑 `uv run python contracts/tools/gen_fixtures.py`，樣本的 diff 會出現在同一個 commit，審查時一眼可見。
- 成本表帶 `pending_legislation` 區段的回測，結果頁要把它列進 limitations（WP-H 驗收）。
- 只做多：放空模板留給 StrategySpec v2（`schema_version` 升為 2）。
