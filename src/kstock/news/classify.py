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

# 關鍵字只放能明確指向產業的詞。邊界刻意收窄的例子：
# - 單獨的「電子」不列入（「電子盤」是交易盤面，會誤歸期油新聞）；改用
#   「電子股／電子零組件」等明確產業詞。
# - 「匯率／匯價／金價／油價／美元」不列入金融業：純匯率與商品價格的
#   總經題材沒有產業歸屬，維持未分類；利率、債券、基金與貨幣政策決策
#   則屬金融體系，列入金融業。
# - 「食品」與「藥物」列入基礎民生業（民生必需與醫療保健）；「食品藥物
#   管理局」這類機關名稱雖含食品，但只要是藥證／新藥新聞，仍正確歸入
#   民生（醫療保健），不影響結果。
_KEYWORDS: dict[Category, tuple[str, ...]] = {
    Category.FINANCE: (
        "銀行", "金控", "保險", "壽險", "產險", "證券商", "證券", "期貨商",
        "信託", "信用卡", "存款利率", "放款", "貸款",
        "債券", "基金", "升息", "降息", "貨幣政策", "央行", "中央銀行",
        "富邦金", "國泰金", "中信金", "華南金", "元大金", "永豐金", "新光金",
        "開發金", "兆豐金", "玉山金", "第一金", "合庫金", "彰化銀", "華南銀",
        "台企銀", "土地銀行", "國泰世華", "花旗", "聯邦銀行",
    ),
    Category.TECHNOLOGY: (
        "半導體", "晶圓", "封測", "封裝", "載板", "MLCC", "ABF", "IC設計",
        "IC製造", "晶片", "台積電", "聯電", "日月光", "鴻海", "廣達", "仁寶",
        "緯創", "技嘉", "華碩", "宏碁", "輝達", "蘋果", "GitLab",
        "伺服器", "記憶體", "DRAM", "NAND", "面板", "光電", "散熱", "網通",
        "智慧手機", "手機", "電腦", "筆電", "螢幕", "顯示器", "電競", "電池",
        "遊戲", "電玩",
        "雲端", "軟體", "資通", "資訊", "資安",
        "AI", "人工智慧", "程式碼", "系統更新", "電子股", "電子零組件",
        "Claude", "Anthropic",
    ),
    Category.ESSENTIALS: (
        "超商", "零售", "量販", "百貨", "食品", "食品廠", "食品業", "食品股",
        "飲料", "餐飲", "火鍋", "農產品", "漁產品", "民生消費", "民生必需", "必需品",
        "生活用品", "家用品", "統一超", "全聯", "家樂福", "屈臣氏",
        "台電", "電力", "水電", "燃氣", "自來水", "公用事業", "電信",
        "汽車", "車用",
        "醫療", "醫藥", "醫療保健", "醫院", "保健", "生技", "製藥", "藥物",
        "藥品", "CDMO", "新藥", "藥證", "臨床試驗", "疫苗", "抗癌",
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
