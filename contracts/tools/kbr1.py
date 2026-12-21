"""KBR1 二進位日K格式的參考編解碼（規格見 contracts/README.md 與設計文件 §6.2）。

只用標準庫，目的是產生位元組樣本並作為「可執行的規格」；正式寫入器在 kstock.serving（WP-B）、
解碼器在 web/src/data（WP-F1），兩者都必須與 contracts/fixtures/kbr/ 的樣本逐位元組一致。
正式程式不得 import 本模組（rule: contract-tools-not-imported），否則互測失去獨立性。
"""

from __future__ import annotations

import math
import struct
from datetime import date, timedelta

MAGIC = b"KBR1"
PRICE_SCALE = 100
HEADER_SIZE = 16
INT32_MIN = -(2**31)
PRICE_COLUMNS = ("open", "high", "low", "close")
FLOAT_COLUMNS = ("volume_shares", "turnover_twd")
EPOCH = date(1970, 1, 1)
# 價格 × 100 與最近整數的容許誤差：超過即視為非 0.01 元整數倍（資料異常），拒絕寫入
SCALE_TOLERANCE = 1e-6


class KBRError(ValueError):
    """輸入不符 KBR1 規格；code 為穩定的錯誤代碼（樣本 manifest 與 TS 解碼器共用）。

    解碼：magic（標頭不是 KBR1）、unsupported（price_scale／flags 不支援）、length（長度與 n 不符）。
    編碼：not_cent（價格不是 0.01 元整數倍）、range（超出 int32）、order（日期非嚴格遞增）、shape（欄長不一）。
    """

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(f"{code}: {msg}")
        self.code = code


def _to_days(iso: str) -> int:
    return (date.fromisoformat(iso) - EPOCH).days


def _to_iso(days: int) -> str:
    return (EPOCH + timedelta(days=days)).isoformat()


def _encode_price(value: float | None) -> int:
    if value is None:
        return INT32_MIN
    scaled = value * PRICE_SCALE
    rounded = round(scaled)
    if abs(scaled - rounded) > SCALE_TOLERANCE:
        raise KBRError("not_cent", f"價格 {value!r} 不是 0.01 元的整數倍")
    if not (INT32_MIN < rounded <= 2**31 - 1):
        raise KBRError("range", f"價格 {value!r} 超出 int32 範圍")
    return int(rounded)


def _decode_price(raw: int) -> float | None:
    return None if raw == INT32_MIN else raw / PRICE_SCALE


def padding_size(n: int) -> int:
    """int32 區段結束位置補到 8 bytes 對齊所需的 bytes 數。"""
    return (-(HEADER_SIZE + 4 * 5 * n)) % 8


def encode(columns: dict[str, list]) -> bytes:
    """欄式資料 → KBR1 bytes。

    columns 需含 date（ISO 字串）、open/high/low/close（元，可為 None）、
    volume_shares/turnover_twd（可為 None）；日期須嚴格遞增。
    """
    dates = columns["date"]
    n = len(dates)
    for name in ("date", *PRICE_COLUMNS, *FLOAT_COLUMNS):
        if len(columns[name]) != n:
            raise KBRError("shape", f"欄位 {name} 長度 {len(columns[name])} ≠ {n}")
    days = [_to_days(d) for d in dates]
    if any(b <= a for a, b in zip(days, days[1:])):
        raise KBRError("order", "date 必須嚴格遞增（升冪且唯一）")

    out = bytearray(struct.pack("<4sIII", MAGIC, n, PRICE_SCALE, 0))
    out += struct.pack(f"<{n}i", *days)
    for name in PRICE_COLUMNS:
        out += struct.pack(f"<{n}i", *(_encode_price(v) for v in columns[name]))
    out += b"\x00" * padding_size(n)
    for name in FLOAT_COLUMNS:
        out += struct.pack(f"<{n}d", *(math.nan if v is None else float(v) for v in columns[name]))
    return bytes(out)


def decode(data: bytes) -> dict:
    """KBR1 bytes → {"n", "price_scale", "columns"}；缺值為 None。"""
    if len(data) < HEADER_SIZE:
        raise KBRError("length", "長度不足 16 bytes 標頭")
    magic, n, scale, flags = struct.unpack_from("<4sIII", data, 0)
    if magic != MAGIC:
        raise KBRError("magic", f"magic 錯誤：{magic!r}")
    if scale != PRICE_SCALE or flags != 0:
        raise KBRError("unsupported", f"不支援的 price_scale={scale} 或 flags={flags}")
    expected = HEADER_SIZE + 20 * n + padding_size(n) + 16 * n
    if len(data) != expected:
        raise KBRError("length", f"長度 {len(data)} ≠ 預期 {expected}")

    offset = HEADER_SIZE
    days = struct.unpack_from(f"<{n}i", data, offset)
    offset += 4 * n
    columns: dict[str, list] = {"date": [_to_iso(d) for d in days]}
    for name in PRICE_COLUMNS:
        columns[name] = [_decode_price(v) for v in struct.unpack_from(f"<{n}i", data, offset)]
        offset += 4 * n
    offset += padding_size(n)
    for name in FLOAT_COLUMNS:
        values = struct.unpack_from(f"<{n}d", data, offset)
        columns[name] = [None if math.isnan(v) else v for v in values]
        offset += 8 * n
    return {"n": n, "price_scale": scale, "columns": columns}
