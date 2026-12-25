"""正本分割檔的型別對齊與依來源優先序合併（純 DataFrame 運算，不碰檔案）。"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from kstock.models.schema import OFFICIAL_SOURCE_PREFIXES, SOURCE_PRIORITY, TABLE_DTYPES

_PRIORITY = "__priority"
_OLD = "__old"
_HIT = "__hit"


@dataclass(frozen=True)
class MergeResult:
    """合併結果。added + updated + unchanged + blocked ＝ 本批不重複的鍵數。"""

    frame: pl.DataFrame
    delta: pl.DataFrame  # 要寫進資料庫的列：新增與更新
    added: int
    updated: int
    unchanged: int
    blocked: int  # 因來源優先序較低而未寫入
    overridden: int  # updated 中，由較高優先序來源蓋掉較低者
    batch_duplicates: int  # 本批內同鍵多列、合併時丟棄的列數
    changed: bool  # 內容與既有檔不同，需要重寫


def align(df: pl.DataFrame, table: str, *, fill_missing: bool = False) -> pl.DataFrame:
    """依 ``TABLE_DTYPES`` 排欄序並做無損轉型；schema 外的欄位原樣排在最後。

    缺欄位、或轉型會遺失資訊（小數轉整數、字串轉數值、日期時間截成日期…）時 raise ValueError。
    ``fill_missing`` 只給讀取既有檔用：舊檔缺少後來新增的欄位時補空值。
    """
    dtypes = TABLE_DTYPES[table]
    missing = [c for c in dtypes if c not in df.columns]
    if missing and not fill_missing:
        raise ValueError(f"{table} 缺少欄位：{missing}")
    columns = [
        _cast(df[name], dtype, table) if name in df.columns else pl.repeat(None, df.height, dtype=dtype, eager=True).alias(name)
        for name, dtype in dtypes.items()
    ]
    columns += [df[name] for name in df.columns if name not in dtypes]
    return pl.DataFrame(columns)


def _cast(series: pl.Series, target: pl.DataType, table: str) -> pl.Series:
    source = series.dtype
    if source == target:
        return series
    if source == pl.Null:
        return series.cast(target)
    if target == pl.Float64 and (source.is_integer() or source.is_float()):
        return series.cast(target)
    if target == pl.Int64:
        if source.is_integer():
            return series.cast(target)
        if source.is_float():
            values = series.drop_nulls()
            if (values.is_finite() & (values == values.round(0))).all():
                return series.cast(target)
    if target == pl.Utf8 and isinstance(source, (pl.Categorical, pl.Enum)):
        return series.cast(target)
    if isinstance(target, pl.Datetime) and isinstance(source, pl.Datetime) and source.time_zone is None:
        converted = series.cast(target)
        if converted.cast(source).equals(series):
            return converted
    raise ValueError(f"{table}.{series.name}：型別 {source} 無法無損轉成 {target}")


def merge_partition(table: str, existing: pl.DataFrame | None, incoming: pl.DataFrame, keys: tuple[str, ...]) -> MergeResult:
    """把已對齊的 ``incoming`` 併入既有分割檔內容，回傳依鍵排序的結果。

    同鍵先比來源優先序，同級取後寫者；較低級只能補洞。schema 外的欄位必須與既有檔一致。
    """
    on = list(keys)
    new = _resolve(incoming, on)
    if existing is None:
        old = new.clear()
    else:
        _check_extra_columns(table, existing, incoming)
        old = _resolve(align(existing, table, fill_missing=True).select(incoming.columns), on)

    values = [c for c in incoming.columns if c not in keys]
    joined = new.join(old.with_columns(pl.lit(True).alias(_HIT)), on=on, how="left", suffix=_OLD, maintain_order="left")
    hit = pl.col(_HIT).is_not_null()
    wins = hit & (pl.col(_PRIORITY) >= pl.col(_PRIORITY + _OLD))
    differs = pl.any_horizontal([pl.col(c).ne_missing(pl.col(c + _OLD)) for c in values])
    flags = joined.with_columns(
        (~hit).alias("added"),
        (wins & differs).fill_null(False).alias("updated"),
        (wins & ~differs).fill_null(False).alias("unchanged"),
        (hit & ~wins).fill_null(False).alias("blocked"),
        (wins & differs & (pl.col(_PRIORITY) > pl.col(_PRIORITY + _OLD))).fill_null(False).alias("overridden"),
    )
    counts = {name: int(flags[name].sum()) for name in ("added", "updated", "unchanged", "blocked", "overridden")}

    winners = flags.filter(pl.col("added") | pl.col("updated")).select(new.columns)
    kept = old.join(winners.select(on), on=on, how="anti")
    frame = pl.concat([kept, winners]).sort(on).drop(_PRIORITY).rechunk()
    collapsed = existing is not None and old.height != existing.height  # 既有檔本身有重複鍵
    return MergeResult(
        frame=frame,
        delta=winners.drop(_PRIORITY),
        batch_duplicates=incoming.height - new.height,
        changed=bool(counts["added"] or counts["updated"] or collapsed),
        **counts,
    )


def _resolve(df: pl.DataFrame, keys: list[str]) -> pl.DataFrame:
    """同鍵只留一列：優先序最高者，同級取最後一列。"""
    source = pl.col("source")
    official = pl.any_horizontal([source.str.starts_with(prefix) for prefix in OFFICIAL_SOURCE_PREFIXES])
    priority = (
        pl.when(official)
        .then(pl.lit(SOURCE_PRIORITY["twse"]))
        .otherwise(source.replace_strict(SOURCE_PRIORITY, default=0, return_dtype=pl.Int64))
        .fill_null(0)
    )
    ranked = df.with_columns(priority.alias(_PRIORITY)).sort(_PRIORITY, maintain_order=True)
    return ranked.unique(subset=keys, keep="last", maintain_order=True)


def _check_extra_columns(table: str, existing: pl.DataFrame, incoming: pl.DataFrame) -> None:
    dtypes = TABLE_DTYPES[table]
    old_extra = set(existing.columns) - set(dtypes)
    new_extra = set(incoming.columns) - set(dtypes)
    if old_extra != new_extra:
        raise ValueError(f"{table} 的 schema 外欄位與既有檔不一致：既有 {sorted(old_extra)}、本批 {sorted(new_extra)}")
