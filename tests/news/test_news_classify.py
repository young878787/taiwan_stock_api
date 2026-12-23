from datetime import datetime
from zoneinfo import ZoneInfo

from kstock.news.classify import Category, classify_item
from kstock.news.sources import NewsItem

TAIPEI = ZoneInfo("Asia/Taipei")


def _item(title: str, summary: str = "") -> NewsItem:
    return NewsItem(
        title=title,
        url="https://example.com/news/1",
        source_id="yahoo",
        source_name="Yahoo股市",
        published=datetime(2026, 12, 23, 9, 0, tzinfo=TAIPEI),
        summary=summary,
    )


def test_classify_finance_by_bank_keyword():
    assert classify_item(_item("華南銀行調升存款利率")) is Category.FINANCE


def test_classify_technology_by_semiconductor_keyword():
    assert classify_item(_item("台積電 CoWoS 產能持續擴大")) is Category.TECHNOLOGY


def test_classify_essentials_by_retail_and_food_keywords():
    assert classify_item(_item("統一超與全聯爭食零售商機")) is Category.ESSENTIALS
    assert classify_item(_item("食品廠調漲飲料價格")) is Category.ESSENTIALS


def test_classify_uncategorized_when_no_keyword_hit():
    # 總經／國際新聞不應被強行歸入任何產業
    assert classify_item(_item("加權指數收盤上漲，美股漲跌互見")) is Category.UNCATEGORIZED


def test_classify_uncategorized_on_tie():
    # 同時命中金融與科技各一詞，無法判定主產業 → 未分類
    assert classify_item(_item("銀行股與半導體股輪動")) is Category.UNCATEGORIZED


def test_classify_no_false_positive_from_generic_words():
    # 「電子盤」是交易盤面，不是科技產業
    assert classify_item(_item("兩大期油亞洲盤初漲跌互見", summary="亞洲電子盤初漲跌互見")) is Category.UNCATEGORIZED


def test_classify_essentials_healthcare_and_automotive():
    # 醫療保健與車用屬基礎民生業
    assert classify_item(_item("美時抗癌新藥拿下美國藥證", summary="取得美國食品藥物管理局核准")) is Category.ESSENTIALS
    assert classify_item(_item("瑞博生物提交靶向藥物臨床試驗申請")) is Category.ESSENTIALS
    assert classify_item(_item("通用汽車攜手Google推OnStar AI語音助理", summary="車用語音助理升級")) is Category.ESSENTIALS


def test_classify_technology_supply_chain_and_platforms():
    assert classify_item(_item("大摩揭MLCC、ABF載板「3大焦點」", summary="先進封裝載板供應格局")) is Category.TECHNOLOGY
    assert classify_item(_item("GitLab整合新模型", summary="程式碼託管平台人工智慧")) is Category.TECHNOLOGY
    assert classify_item(_item("輝達慘遭標普降評", summary="AI供應鏈受壓")) is Category.TECHNOLOGY
    assert classify_item(_item("蘋果推系統更新", summary="iOS系統更新內建數位簽章")) is Category.TECHNOLOGY


def test_classify_finance_rates_bonds_funds():
    assert classify_item(_item("央行宣布升息一碼", summary="貨幣政策決議")) is Category.FINANCE
    assert classify_item(_item("養老基金買盤支撐指數", summary="基金與對沖基金進場")) is Category.FINANCE
    assert classify_item(_item("公司債殖利率走高", summary="債券市場")) is Category.FINANCE


def test_classify_margin_rate_is_not_finance():
    # 「毛利率」含「利率」子字串，不應誤歸金融業
    assert classify_item(_item("鈺齊-KY生產效率優化", summary="毛利率也將同步回升")) is Category.UNCATEGORIZED


def test_classify_hardware_and_ai_platform_in_technology():
    assert classify_item(_item("飛利浦推平價電競螢幕", summary="電競顯示器")) is Category.TECHNOLOGY
    assert classify_item(_item("Anthropic推Claude 3D Builds", summary="Claude測試版")) is Category.TECHNOLOGY


def test_classify_essentials_cdmo_and_food_service():
    assert classify_item(_item("保瑞CDMO接單創高", summary="委託製造")) is Category.ESSENTIALS
    assert classify_item(_item("連鎖火鍋店遭惡搞", summary="餐飲業者")) is Category.ESSENTIALS


def test_classify_gaming_in_technology():
    assert classify_item(_item("任天堂公開電玩電影預告")) is Category.TECHNOLOGY
    assert classify_item(_item("Steam冬特盤點遊戲")) is Category.TECHNOLOGY


def test_classify_pure_fx_and_commodity_prices_stay_uncategorized():
    # 純匯率／金價／油價總經題材不硬塞金融業
    assert classify_item(_item("美元匯價示弱，黃金現貨上揚")) is Category.UNCATEGORIZED
    assert classify_item(_item("金價連跌三天")) is Category.UNCATEGORIZED
    assert classify_item(_item("國際油價大漲逾3%")) is Category.UNCATEGORIZED


def test_classify_telecom_and_food_in_essentials():
    assert classify_item(_item("電信業者推出新資費")) is Category.ESSENTIALS
    assert classify_item(_item("食品廠調漲飲料價格")) is Category.ESSENTIALS


def test_classify_uses_summary_and_majority_wins():
    item = _item("權值股走勢", summary="台積電與聯電領漲，半導體族群走強")
    assert classify_item(item) is Category.TECHNOLOGY
