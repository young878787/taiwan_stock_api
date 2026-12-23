"""上市櫃宇宙的代碼篩選與融資融券交易單位（WP-A2／A4 共用；附錄 §7）。

納入：普通股（含特別股、TDR、KY、創新板）、ETF、ETN、受益證券。
排除：權證、牛熊證、可轉債、股款繳納憑證、封閉式基金（`00[0-4]\\d`，暫定）。
"""

from __future__ import annotations

import re

_INCLUDE = re.compile(
    r"^(?:00[5-9]\d|00\d{3}[0-9A-Z]?|01\d{3}T|02\d{3}[0-9A-Z]|91\d{4}|[1-9]\d{3}(?:[A-Z]\d?)?)$"
)
_FOREIGN_CURRENCY_ETF = re.compile(r"^00\d{3}[KC]$")


def is_listed_universe(code: str, name: str | None = None, market: str | None = None) -> bool:
    """`code` 是否屬於入庫宇宙（全字串比對，呼叫端先去空白）。

    目前只看代碼；`name`、`market` 保留給日後無法單靠代碼區分的類別。
    """
    return _INCLUDE.fullmatch(code) is not None


def lot_shares(code: str) -> int:
    """融資融券「一交易單位」的股數（受益權單位數）。

    一般為 1000；代號第六碼 K、C 的外幣交易 ETF 為 100。依據是櫃買中心 dailyQuotes 回應的 notes：
    「ETF證券代號第六碼為K、C者，表示該ETF以外幣交易，其一交易單位(張)應為100受益權或其整倍數」。
    錄製樣本裡沒有這類代號的融資融券列，**尚無第二來源驗證**。
    """
    return 100 if _FOREIGN_CURRENCY_ETF.fullmatch(code) else 1000
