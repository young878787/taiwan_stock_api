"""服務層：把正本日K建成前端用的 KBR1 分塊、meta 與標的清單（設計文件 D4、§6.2）。

`data/serve/` 是衍生物，可整個刪掉重建；本套件只讀正本、只寫 `serve_dir`，且假設同一時間
只有一個寫入者（collector 或拿到同一把鎖的 CLI）。
"""

from kstock.serving.build import RebuildReport, SymbolFailure, rebuild
from kstock.serving.kbr import KbrError, decode_kbr1, encode_kbr1
from kstock.serving.layout import load_meta, load_symbols
from kstock.serving.quotes import latest_quotes

__all__ = [
    "KbrError",
    "RebuildReport",
    "SymbolFailure",
    "decode_kbr1",
    "encode_kbr1",
    "latest_quotes",
    "load_meta",
    "load_symbols",
    "rebuild",
]
