"""官方回補的工作單位：每個單位要打哪些端點、怎麼解析、哪些日期要做、估計多久。

抓取與解析全部重用 `kstock.adapters` 的官方函式；本模組不寫任何檔案。
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import polars as pl

from kstock.adapters import monthly_revenue, tpex, twse
from kstock.adapters.official import MIN_INTERVAL_S, OfficialClient
from kstock.adapters.official_corporate import ENDPOINTS
from kstock.ingest.gate import FLOORS
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore

TABLES = ("daily", "institutional", "margin", "index", "adj_event", "issued_shares", "monthly_revenue")
MARKETS = ("TSE", "OTC")
DAILY_TABLES = ("daily", "institutional", "margin")  # 一個交易日一個單位
MONTHLY_SNAPSHOT = "issued_shares"  # 一個月一個單位：抓該月最後一個已知交易日
REVENUE = "monthly_revenue"  # 一個月一個單位：整份彙總報表，日期是該月第一天
REVENUE_QUEUE = "MOPS"  # 上市、上櫃報表在同一台主機，排同一條佇列
HOSTS = {"TSE": "www.twse.com.tw", "OTC": "www.tpex.org.tw", REVENUE_QUEUE: monthly_revenue.HOST}
DEFAULT_START = date(2008, 1, 1)
QUIET_START, QUIET_END = time(14, 0), time(19, 30)  # 官方發布時段，一律不發請求

# 官方查得到資料的起點（ADR 0008；margin／institutional／index 只驗證到 2008 年初）
AVAILABLE_FROM = {
    ("daily", "TSE"): date(2004, 2, 11),
    ("daily", "OTC"): date(2007, 4, 23),
    ("institutional", "TSE"): date(2008, 1, 1),
    ("institutional", "OTC"): date(2014, 12, 1),
    ("margin", "TSE"): date(2008, 1, 1),
    ("margin", "OTC"): date(2008, 1, 1),
    ("index", "TSE"): date(2008, 1, 1),
    ("index", "OTC"): date(2008, 1, 1),
    ("issued_shares", "TSE"): date(2008, 1, 2),
    ("issued_shares", "OTC"): date(2007, 4, 23),
    ("monthly_revenue", "TSE"): date(2008, 1, 1),
    ("monthly_revenue", "OTC"): date(2008, 1, 1),
}

# 各年代的列數下限（沒有前一日官方基準時才用）：約取 A0 完整樣本列數（裁到入庫宇宙後）的 0.85 倍。
# 上市行情 2004=693、2008=715、2015=919、2026=1405；上櫃行情 2007=530、2014=679、2026=1024
# 上市法人 2008=657、2012=803、2017=895、2026=1360；上櫃法人 2014-12=430、2018=483、2026=891
# 上市融資券 2008=660、2026=1320；上櫃融資券 2008=408、2026=930
_ERA_FLOORS: dict[tuple[str, str], tuple[tuple[date, int], ...]] = {
    ("daily", "TSE"): ((date(2004, 1, 1), 600), (date(2015, 1, 1), 780), (date(2024, 1, 1), 900)),
    ("daily", "OTC"): ((date(2007, 1, 1), 450), (date(2014, 1, 1), 550), (date(2024, 1, 1), 700)),
    ("institutional", "TSE"): (
        (date(2008, 1, 1), 500), (date(2012, 5, 2), 650), (date(2017, 1, 1), 750), (date(2024, 1, 1), 900),
    ),
    ("institutional", "OTC"): ((date(2014, 1, 1), 350), (date(2018, 1, 1), 400), (date(2024, 1, 1), 600)),
    ("margin", "TSE"): ((date(2008, 1, 1), 550), (date(2024, 1, 1), 900)),
    ("margin", "OTC"): ((date(2008, 1, 1), 340), (date(2024, 1, 1), 700)),
}
# 發行股數的名單與行情表同規模（MI_QFIIS 2008=712、2015=915、2026=1386），沿用行情下限
_ERA_FLOORS |= {("issued_shares", market): _ERA_FLOORS["daily", market] for market in MARKETS}
# 月營收：上市 2008=718、2013=832、2026=1093；上櫃 2008=541、2013=627、2026=903
_ERA_FLOORS |= {
    ("monthly_revenue", "TSE"): ((date(2008, 1, 1), 600), (date(2013, 1, 1), 700), (date(2024, 1, 1), 900)),
    ("monthly_revenue", "OTC"): ((date(2008, 1, 1), 450), (date(2013, 1, 1), 530), (date(2024, 1, 1), 700)),
}


def era_floors(day: date) -> dict[tuple[str, str], int]:
    floors = dict(FLOORS)
    for key, eras in _ERA_FLOORS.items():
        matched = [floor for since, floor in eras if day >= since]
        floors[key] = matched[-1] if matched else eras[0][1]
    return floors


def data_table(table: str) -> str:
    return "index_daily" if table == "index" else table


# ---------------------------------------------------------------- 單位

Fetch = Callable[[OfficialClient], dict | bytes]  # 月營收是 HTML／CSV，回原始位元組


@dataclass(frozen=True)
class Unit:
    table: str
    market: str  # adj_event 為 ALL
    period: str
    start: date
    end: date
    complete: bool = True  # False ＝ 期間還沒走完，寫入後記 partial

    @property
    def key(self) -> tuple[str, str, str]:
        return self.table, self.market, self.period

    @property
    def stream(self) -> tuple[str, str]:
        return self.table, self.market

    @property
    def host(self) -> str:
        """adj_event 跨兩個主機，不適用。"""
        return HOSTS[REVENUE_QUEUE if self.table == REVENUE else self.market]


def _rwd(endpoint: str, base_url: str, **params: str) -> Fetch:
    return lambda client: twse.fetch_rwd(client, endpoint, params, base_url)


def _tpex(endpoint: str, day: date) -> Fetch:
    return lambda client: tpex.fetch(client, endpoint, day)


def fetchers(unit: Unit, base_url: str) -> list[Fetch]:
    """單位要發的請求（一個函式一次請求）；adj_event 不經這裡。"""
    day, ymd = unit.start, f"{unit.start:%Y%m%d}"
    if unit.table == REVENUE:
        return [lambda client: monthly_revenue.fetch(client, day, unit.market).body]
    if unit.table == "index":
        if unit.market == "OTC":
            return [_tpex("inx", day)]
        month = f"{day:%Y%m}01"
        return [_rwd("MI_5MINS_HIST", base_url, date=month), _rwd("MFI94U", base_url, date=month)]
    if unit.table == MONTHLY_SNAPSHOT:
        if unit.market == "OTC":
            return [_tpex("dailyQuotes", day)]
        return [_rwd("MI_QFIIS", base_url, date=ymd, selectType="ALLBUT0999")]
    if unit.market == "OTC":
        return [_tpex({"daily": "dailyQuotes", "institutional": "insti", "margin": "margin"}[unit.table], day)]
    if unit.table == "daily":
        return [_rwd("MI_INDEX", base_url, date=ymd, type="ALLBUT0999")]
    if unit.table == "margin":
        return [_rwd("MI_MARGN", base_url, date=ymd, selectType="ALL")]
    if day >= twse.T86_START:
        return [_rwd("T86", base_url, date=ymd, selectType="ALLBUT0999")]
    return [_rwd(name, base_url, date=ymd) for name in ("TWT38U", "TWT44U", "TWT43U")]


def _month_days(unit: Unit) -> list[date]:
    return [unit.start + timedelta(days=i) for i in range((unit.end - unit.start).days + 1)]


def _parse_index(unit: Unit, payloads: list[dict]) -> pl.DataFrame | None:
    if unit.market == "OTC":
        frames = [tpex.parse_index_history(payloads[0], day) for day in _month_days(unit)]
    else:
        history, returns = payloads
        frames = [twse.parse_taiex_history(history, day) for day in _month_days(unit)]
        frames.append(twse.parse_tri_history(returns).filter(pl.col("date").is_between(unit.start, unit.end)))
    frame = pl.concat(frames)
    return frame if frame.height else None


def parse(unit: Unit, payloads: list) -> pl.DataFrame | None:
    """官方回應 → Normalized Schema；查無資料回 None。"""
    day = unit.start
    if unit.table == REVENUE:
        return monthly_revenue.parse(payloads[0], day, unit.market)
    if unit.table == "index":
        return _parse_index(unit, payloads)
    if unit.table == MONTHLY_SNAPSHOT:
        parser = tpex.parse_issued_shares if unit.market == "OTC" else twse.parse_mi_qfiis
        return parser(payloads[0], day)
    if unit.market == "OTC":
        parser = {"daily": tpex.parse_daily_quotes, "institutional": tpex.parse_insti, "margin": tpex.parse_margin}
        return parser[unit.table](payloads[0], day)
    if unit.table == "daily":
        return twse.parse_mi_index_quotes(payloads[0], day)
    if unit.table == "margin":
        return twse.parse_mi_margn(payloads[0], day)
    if day >= twse.T86_START:
        return twse.parse_t86(payloads[0], day)
    return twse.parse_institutional_split(*payloads, day)


# ---------------------------------------------------------------- 日期與清單


def calendar_days(store: ParquetStore) -> tuple[set[date], set[date]]:
    """(庫內認為是交易日的日期, 日曆標為休市的日期)。交易日＝正本 daily 既有日期 ∪ 日曆交易日。"""
    known: set[date] = set()
    for path in store.normalized_files("daily"):
        known |= set(pl.scan_parquet(path, hive_partitioning=False).select("date").unique().collect()["date"])
    calendar = store.read_normalized("calendar").filter(pl.col("market") == "TSE")
    closed: set[date] = set()
    for day, trading in calendar.select("date", "is_trading_day").iter_rows():
        (known if trading else closed).add(day)
    return known, closed - known


def candidate_days(start: date, end: date, known: set[date], closed: set[date]) -> list[date]:
    """要處理的日期＝庫內交易日（含補行上班的週六）∪ 日曆沒說休市的平日（多出來的靠一次行情請求探測）。"""
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [d for d in days if d in known or (d.weekday() < 5 and d not in closed)]


def _periods(start: date, end: date, months: bool) -> list[tuple[str, date, date, bool]]:
    """[start, end] 依月或年切段：(period, 起, 迄, 整段是否完整涵蓋)。"""
    segments = []
    cursor = date(start.year, start.month if months else 1, 1)
    while cursor <= end:
        if months:
            following = date(cursor.year + cursor.month // 12, cursor.month % 12 + 1, 1)
        else:
            following = date(cursor.year + 1, 1, 1)
        first, last = max(cursor, start), min(following - timedelta(days=1), end)
        period = f"{cursor:%Y-%m}" if months else f"{cursor.year}"
        segments.append((period, first, last, first == cursor and last == following - timedelta(days=1)))
        cursor = following
    return segments


def _monthly_units(market: str, since: date, end: date, days: list[date]) -> list[Unit]:
    """每月一個單位，日期取該月最後一個候選日；`end` 之前整月已過完才算完整。"""
    units = []
    for period, first, last, _ in _periods(since, end, True):
        within = [d for d in days if first <= d <= last]
        if within:
            following = date(first.year + first.month // 12, first.month % 12 + 1, 1)
            day = max(within)
            units.append(Unit(MONTHLY_SNAPSHOT, market, period, day, day, last == following - timedelta(days=1)))
    return units


def _revenue_units(market: str, since: date, end: date) -> list[Unit]:
    """已經結束的每個月一個單位；次月也走完才算完整（申報期限在次月 10 日前後，之後還會更正）。"""
    units = []
    for period, first, last, whole in _periods(since.replace(day=1), end, True):
        if whole:
            following = last + timedelta(days=1)
            after = date(following.year + following.month // 12, following.month % 12 + 1, 1)
            units.append(Unit(REVENUE, market, period, first, last, after - timedelta(days=1) <= end))
    return units


def build_units(
    tables: tuple[str, ...], markets: tuple[str, ...], start: date, end: date, days: list[date]
) -> dict[str, deque[Unit]]:
    """依主機分佇列：`ALL`（除權息，跨兩個主機）、`TSE`、`OTC`、`MOPS`（月營收）；各佇列依日期、表排序（行情排最前）。"""
    queues: dict[str, list[tuple[date, int, Unit]]] = {name: [] for name in ("ALL", *markets, REVENUE_QUEUE)}
    for order, table in enumerate(TABLES):
        if table not in tables:
            continue
        if table == "adj_event":
            queues["ALL"] += [(f, order, Unit(table, "ALL", p, f, to, c)) for p, f, to, c in _periods(start, end, False)]
            continue
        for market in markets:
            since = max(start, AVAILABLE_FROM[table, market])
            if since > end:
                continue
            if table == REVENUE:
                queues[REVENUE_QUEUE] += [(u.start, order, u) for u in _revenue_units(market, since, end)]
            elif table == MONTHLY_SNAPSHOT:
                queues[market] += [(u.start, order, u) for u in _monthly_units(market, since, end, days)]
            elif table == "index":
                queues[market] += [
                    (f, order, Unit(table, market, p, f, to, c)) for p, f, to, c in _periods(since, end, True)
                ]
            else:
                queues[market] += [
                    (d, order, Unit(table, market, d.isoformat(), d, d)) for d in days if d >= since
                ]
    return {name: deque(unit for *_, unit in sorted(items, key=lambda x: x[:2])) for name, items in queues.items()}


# ---------------------------------------------------------------- 估算


def request_counts(
    queues: dict[str, deque[Unit]], known: set[date], base_url: str
) -> tuple[dict[tuple[str, str, int], int], dict[str, int]]:
    """(表, 市場, 年) → 請求數，以及每個主機的請求數。

    庫內不認得的平日多半是休市日：只算行情的一次探測，其餘表會直接記為休市。
    """
    by_year: dict[tuple[str, str, int], int] = {}
    by_host = {host: 0 for host in HOSTS.values()}
    probed = {(u.market, u.start) for units in queues.values() for u in units if u.table == "daily"}
    for units in queues.values():
        for unit in units:
            if unit.table == "adj_event":
                wanted = [e for e in ENDPOINTS.values() if max(unit.start, e.available_from or unit.start) <= unit.end]
                for endpoint in wanted:
                    by_host[HOSTS["TSE" if endpoint.source == "twse" else "OTC"]] += 1
                count = len(wanted)
            else:
                unknown = unit.table in DAILY_TABLES and unit.start not in known
                if unknown and unit.table != "daily" and (unit.market, unit.start) in probed:
                    continue
                count = 1 if unknown else len(fetchers(unit, base_url))
                by_host[unit.host] += count
            key = (unit.table, unit.market, unit.start.year)
            by_year[key] = by_year.get(key, 0) + count
    return by_year, by_host


def finish_time(now: datetime, requests: int, interval_s: float = MIN_INTERVAL_S) -> datetime:
    """單一主機連續跑完 `requests` 次請求的時間點（扣掉每天 14:00–19:30）。"""
    remaining = timedelta(seconds=requests * interval_s)
    cursor = now
    while True:
        opens = cursor.replace(hour=QUIET_END.hour, minute=QUIET_END.minute, second=0, microsecond=0)
        closes = cursor.replace(hour=QUIET_START.hour, minute=QUIET_START.minute, second=0, microsecond=0)
        if QUIET_START <= cursor.time() < QUIET_END:
            cursor = opens
            continue
        if cursor >= opens:
            closes += timedelta(days=1)
        if cursor + remaining <= closes:
            return cursor + remaining
        remaining -= closes - cursor
        cursor = closes


def empty_frame(table: str) -> pl.DataFrame:
    return pl.DataFrame(schema=TABLE_DTYPES[data_table(table)])
