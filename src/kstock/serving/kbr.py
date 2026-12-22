"""KBR1 二進位日K的正式寫入器與解碼器（格式與錯誤代碼見設計文件 §6.2）。

寫入分兩步：`prepare` 把整張表向量化轉成目標型別（含逐列的價格錯誤代碼），`pack` 再對任意
連續列段直接複製欄位緩衝區。全市場建置只需 `prepare` 一次，`encode_kbr1` 走同一條路。
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence
from datetime import date

import polars as pl
import pyarrow as pa
import pyarrow.compute as pc

MAGIC = b"KBR1"
PRICE_SCALE = 100
HEADER = struct.Struct("<4sIII")
INT32_MIN = -(2**31)  # 價格缺值
INT32_MAX = 2**31 - 1
PRICE_COLUMNS = ("open", "high", "low", "close")
FLOAT_COLUMNS = ("volume_shares", "turnover_twd")
COLUMNS = ("date", *PRICE_COLUMNS, *FLOAT_COLUMNS)
# 價格 × 100 與最近整數的容許誤差：超過即非 0.01 元整數倍（資料異常）
_SCALE_TOLERANCE = 1e-6


class KbrError(ValueError):
    """不符 KBR1 規格；`code` 兩端一致。

    解碼：magic、unsupported、length。編碼：not_cent、range、order、shape。
    """

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(f"{code}: {msg}")
        self.code = code


def _padding(n: int) -> int:
    """int32 區段之後補到 8 bytes 對齊的長度。"""
    return (-(HEADER.size + 20 * n)) % 8


def _price_error(name: str) -> pl.Expr:
    value = pl.col(name).cast(pl.Float64)
    scaled = value * PRICE_SCALE
    rounded = scaled.round()
    # polars 把 NaN 視為大於一切，inf／NaN 必須先分開判斷
    return (
        pl.when(value.is_null())
        .then(None)
        .when(value.is_infinite())
        .then(pl.lit("range"))
        .when(value.is_nan() | ((scaled - rounded).abs() > _SCALE_TOLERANCE))
        .then(pl.lit("not_cent"))
        .when((rounded <= INT32_MIN) | (rounded > INT32_MAX))
        .then(pl.lit("range"))
        .alias(f"bad_{name}")
    )


def prepare(frame: pl.DataFrame) -> pl.DataFrame:
    """`COLUMNS` 欄位 → 緩衝區可直接寫出的型別；另附 `bad_<價格欄>` 錯誤代碼（正常為 null）。"""
    errors = frame.select(_price_error(name) for name in PRICE_COLUMNS)
    values = frame.select(COLUMNS).hstack(errors)
    prices = [
        pl.when(pl.col(f"bad_{name}").is_null() & pl.col(name).is_not_null())
        .then((pl.col(name).cast(pl.Float64) * PRICE_SCALE).round())
        .otherwise(INT32_MIN)
        .cast(pl.Int32)
        .alias(name)
        for name in PRICE_COLUMNS
    ]
    floats = [
        # 缺值與任何 NaN 一律寫成同一個位元樣式
        pl.when(pl.col(name).is_null() | pl.col(name).cast(pl.Float64).is_nan())
        .then(float("nan"))
        .otherwise(pl.col(name).cast(pl.Float64))
        .alias(name)
        for name in FLOAT_COLUMNS
    ]
    return values.with_columns(pl.col("date").cast(pl.Int32), *prices, *floats).rechunk()


def _raw(series: pl.Series) -> pa.Buffer:
    """無缺值數值欄的原始 little-endian 位元組（不複製）。"""
    array = series.to_arrow()
    width = array.type.bit_width // 8
    return array.buffers()[1].slice(array.offset * width, len(array) * width)


def pack(prepared: pl.DataFrame, offset: int = 0, length: int | None = None) -> bytes:
    """`prepare` 結果的一段連續列 → KBR1；日期非嚴格遞增或價格不合規時 raise。"""
    part = prepared.slice(offset, length)
    n = part.height
    step = part["date"].diff().min()
    if step is not None and step <= 0:
        raise KbrError("order", "date 必須嚴格遞增（升冪且唯一）")
    for name in PRICE_COLUMNS:
        codes = part[f"bad_{name}"]
        if codes.null_count() < n:
            row = codes.is_not_null().arg_true()[0]
            day = part["date"].cast(pl.Date)[row]
            raise KbrError(codes[row], f"{day} 的 {name} 不是可表示的 0.01 元整數倍價格")
    return b"".join(
        [
            HEADER.pack(MAGIC, n, PRICE_SCALE, 0),
            *(_raw(part[name]) for name in ("date", *PRICE_COLUMNS)),
            b"\x00" * _padding(n),
            *(_raw(part[name]) for name in FLOAT_COLUMNS),
        ]
    )


def encode_kbr1(columns: pl.DataFrame | Mapping[str, Sequence | pl.Series]) -> bytes:
    """欄式資料 → KBR1。

    需含 `date`（`pl.Date`、`date` 物件或 ISO 字串）、open/high/low/close（元，可缺）、
    volume_shares/turnover_twd（可缺）；DataFrame 多出的欄位忽略。
    """
    values = {name: columns[name] for name in COLUMNS}
    if len({len(v) for v in values.values()}) > 1:
        raise KbrError("shape", f"欄長不一：{ {k: len(v) for k, v in values.items()} }")
    days = values["date"]
    if not (isinstance(days, pl.Series) and days.dtype == pl.Date):
        days = [date.fromisoformat(d) if isinstance(d, str) else d for d in days]
    frame = pl.DataFrame(
        [pl.Series("date", days, dtype=pl.Date)]
        + [pl.Series(name, values[name], dtype=pl.Float64, strict=False) for name in COLUMNS[1:]]
    )
    return pack(prepare(frame))


def decode_kbr1(data: bytes) -> pl.DataFrame:
    """KBR1 → DataFrame（date 為 `pl.Date`、價格為元、缺值為 null）。"""
    if len(data) < HEADER.size:
        raise KbrError("length", "長度不足 16 bytes 標頭")
    magic, n, scale, flags = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise KbrError("magic", f"magic 錯誤：{magic!r}")
    if scale != PRICE_SCALE or flags != 0:
        raise KbrError("unsupported", f"不支援的 price_scale={scale} 或 flags={flags}")
    expected = HEADER.size + 20 * n + _padding(n) + 16 * n
    if len(data) != expected:
        raise KbrError("length", f"長度 {len(data)} ≠ 預期 {expected}")

    offset = HEADER.size

    def column(kind: pa.DataType) -> pa.Array:
        nonlocal offset
        size = n * (kind.bit_width // 8)
        buffer = pa.py_buffer(data[offset : offset + size])
        offset += size
        return pa.Array.from_buffers(kind, n, [None, buffer])

    def price(raw: pa.Array) -> pa.Array:
        # 不用 polars 的除法：它改成乘倒數，結果可能差 1 ULP（5105 / 100 ≠ 51.05）
        yuan = pc.divide(raw.cast(pa.float64()), float(PRICE_SCALE))
        return pc.if_else(pc.equal(raw, INT32_MIN), pa.scalar(None, pa.float64()), yuan)

    columns = {"date": column(pa.int32()).cast(pa.date32())}
    for name in PRICE_COLUMNS:
        columns[name] = price(column(pa.int32()))
    offset += _padding(n)
    for name in FLOAT_COLUMNS:
        columns[name] = column(pa.float64())
    return pl.from_arrow(pa.table(columns)).with_columns(pl.col(name).fill_nan(None) for name in FLOAT_COLUMNS)
