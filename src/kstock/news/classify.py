"""新聞產業分類：關鍵字計分，命中不足或並列一律歸未分類。

分類規則是可解釋的關鍵字表（標題＋摘要），不是模型推論；不確定就不歸類，
避免把總經、國際或個股雜訊強行塞進產業。需要更精確的產業標籤時，應改用
正式產業分類資料（例如證交所產業別），而不是擴大關鍵字表。
"""

from __future__ import annotations

from enum import StrEnum

from kstock.news.sources import NewsItem


class Category(StrEnum):
    FINANCE = "金融業"
    TECHNOLOGY = "科技業"
    ESSENTIALS = "基礎民生業"
    UNCATEGORIZED = "未分類"


CATEGORY_ORDER: tuple[Category, ...] = (
    Category.FINANCE,
    Category.TECHNOLOGY,
    Category.ESSENTIALS,
    Category.UNCATEGORIZED,
)

# 關鍵字只放能明確指向產業的詞；宏觀詞（通膨、升息、加權指數）不列入，
# 免得總經新聞被誤歸金融業。
_KEYWORDS: dict[Category, tuple[str, ...]] = {
    Category.FINANCE: (
        "銀行", "金控", "保險", "壽險", "產險", "證券商", "證券", "期貨商",
        "信託", "信用卡", "存款利率", "放款", "央行", "中央銀行",
        "富邦金", "國泰金", "中信金", "華南金", "元大金", "永豐金", "新光金",
        "開發金", "兆豐金", "玉山金", "第一金", "合庫金", "彰化銀", "華南銀",
        "台企銀", "土地銀行", "國泰世華", "花旗", "聯邦銀行",
    ),
    Category.TECHNOLOGY: (
        "半導體", "晶圓", "封測", "IC設計", "IC製造", "晶片", "台積電", "聯電",
        "日月光", "鴻海", "廣達", "仁寶", "緯創", "技嘉", "華碩", "宏碁",
        "伺服器", "記憶體", "DRAM", "NAND", "面板", "光電", "散熱", "網通",
        "電信", "智慧手機", "雲端", "軟體", "資通",
    ),
    Category.ESSENTIALS: (
        "超商", "零售", "量販", "百貨", "食品廠", "食品業", "食品股", "飲料", "農產品", "漁產品",
        "台電", "電力", "燃氣", "自來水", "公用事業", "民生必需", "必需品",
        "生活用品", "家用品", "統一超", "全聯", "家樂福", "屈臣氏",
    ),
}


def classify_item(item: NewsItem) -> Category:
    """回傳唯一最高分產業；無命中或並列最高分時回傳未分類。"""
    haystack = f"{item.title} {item.summary}"
    scores = {
        category: sum(1 for keyword in keywords if keyword in haystack)
        for category, keywords in _KEYWORDS.items()
    }
    best = max(scores.values(), default=0)
    if best == 0:
        return Category.UNCATEGORIZED
    winners = [category for category, score in scores.items() if score == best]
    return winners[0] if len(winners) == 1 else Category.UNCATEGORIZED
