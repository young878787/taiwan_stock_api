"""契約模型的共用基底與型別：語意對齊 contracts/ 的 JSON Schema（Draft 2020-12）。

- 嚴格型別（字串不轉數字、布林不當數字）、不接受多餘欄位、不接受 NaN／Infinity。
- 日期與時間保留呼叫端送來的字串，不改寫格式。
- Schema 中「可省略但不可為 null」的欄位：宣告型別不含 None、預設 None，序列化時省略。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from pydantic.fields import FieldInfo


def _drop_null_defaults(schema: dict[str, Any], model: type[BaseModel]) -> None:
    """「可省略但不可為 null」的欄位不在 JSON Schema（OpenAPI）宣告 default: null。"""
    for name, info in model.model_fields.items():
        if _is_absent_optional(info):
            schema.get("properties", {}).get(name, {}).pop("default", None)


def _is_absent_optional(info: FieldInfo) -> bool:
    return info.default is None and type(None) not in get_args(info.annotation)


class ContractModel(BaseModel):
    """所有契約模型的基底；`to_contract()` 回傳可直接通過 Schema 的 dict（只含實際給過的欄位）。"""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, json_schema_extra=_drop_null_defaults)

    @model_serializer(mode="wrap")
    def _omit_absent_optionals(self, handler: SerializerFunctionWrapHandler):
        # 不標註回傳型別：標了會讓 OpenAPI 的序列化 Schema 退化成任意物件。
        if self is None:  # 可省略的巢狀模型欄位為 None 時，pydantic 仍會呼叫子模型的序列化器
            return None
        data = handler(self)
        for name, info in type(self).model_fields.items():
            if _is_absent_optional(info) and getattr(self, name) is None:
                data.pop(name, None)
        return data

    def to_contract(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_unset=True)


class UnstorableText(ValueError):
    """文字含 NUL 字元：JSON 允許，PostgreSQL 的 jsonb 存不進去。"""


def dump_json(value: Any) -> str:
    """要寫進 jsonb 的文字。"""
    if isinstance(value, ContractModel):
        value = value.to_contract()
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if "\\u0000" in text and "\0" in _texts(value):
        raise UnstorableText("內容不得含 NUL 字元")
    return text


def _texts(value: Any) -> str:
    if isinstance(value, dict):
        return "".join(str(key) + _texts(item) for key, item in value.items())
    if isinstance(value, list):
        return "".join(map(_texts, value))
    return value if isinstance(value, str) else ""


def _json_integer(value: Any) -> Any:
    """JSON Schema 的 integer 接受 20.0、不接受 true。"""
    if isinstance(value, bool):
        raise ValueError("需為整數，不接受布林")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


_RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]([01]\d|2[0-3]):[0-5]\d)")


def _check_date(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("日期格式須為 YYYY-MM-DD")
    date.fromisoformat(value)
    return value


def _check_datetime(value: str) -> str:
    if not _RFC3339.fullmatch(value):
        raise ValueError("時間格式須為 RFC 3339 且帶時區，例 2026-12-21T20:30:00+08:00")
    datetime.fromisoformat(value.upper())
    return value


JsonInt = Annotated[int, BeforeValidator(_json_integer)]
SchemaVersion = Annotated[Literal[1], BeforeValidator(_json_integer)]
IsoDate = Annotated[str, AfterValidator(_check_date), Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, AfterValidator(_check_datetime), Field(json_schema_extra={"format": "date-time"})]
UuidStr = Annotated[
    str,
    Field(
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
        json_schema_extra={"format": "uuid"},
    ),
]
Symbol = Annotated[str, Field(pattern=r"^[0-9]{4}[0-9A-Z]{0,2}$")]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")]
DataVersion = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\+[0-9a-f]{8}$")]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
