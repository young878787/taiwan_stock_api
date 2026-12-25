"""策略積木（計畫書 2.2）：登錄、目錄與參數檢查。

這一層不載入編譯核心，API 服務可以直接用：`check` 只依 `contracts/strategy_blocks.json` 檢查。
真正計算的是 `library/`（積木本體）與 `evaluate`，只有回測服務會載入。
"""
