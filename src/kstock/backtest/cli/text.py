"""報告的版面（同一份內容輸出成終端機文字與 Markdown）與進度顯示。"""

from __future__ import annotations

import sys
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

Say = Callable[[str], None]  # 顯示進度


@dataclass(frozen=True)
class Table:
    """第一欄靠左，其餘靠右；`left` 列出其他也要靠左的欄。"""

    headers: Sequence[str]
    rows: Sequence[Sequence[str]]
    left: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Section:
    title: str
    items: Sequence[str | Table]


def width(text: str) -> int:
    """終端機裡的寬度：中文與全形字佔兩格。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 0 if unicodedata.combining(ch) else 1 for ch in text)


def _pad(text: str, size: int, left: bool) -> str:
    space = " " * (size - width(text))
    return text + space if left else space + text


def table_text(table: Table, indent: str = "  ") -> list[str]:
    lines = [table.headers, *table.rows]
    sizes = [max(width(line[i]) for line in lines) for i in range(len(table.headers))]
    out = [indent + "  ".join(_pad(c, s, i == 0 or i in table.left) for i, (c, s) in enumerate(zip(line, sizes, strict=True))).rstrip() for line in lines]
    return [out[0], indent + "  ".join("─" * s for s in sizes), *out[1:]]


def to_text(sections: Sequence[Section]) -> str:
    out: list[str] = []
    for section in sections:
        out += ["", f"【{section.title}】"]
        for item in section.items:
            out += table_text(item) if isinstance(item, Table) else [f"  {item}"]
    return "\n".join(out[1:]) + "\n"


def to_markdown(title: str, sections: Sequence[Section]) -> str:
    out = [f"# {title}"]
    for section in sections:
        out += ["", f"## {section.title}", ""]
        before: str | Table | None = None
        for item in section.items:
            if isinstance(item, Table):
                cells = [[c.replace("|", "\\|") for c in line] for line in (item.headers, *item.rows)]
                rule = [":--" if i == 0 or i in item.left else "--:" for i in range(len(item.headers))]
                out += ([""] if isinstance(before, str) else []) + [f"| {' | '.join(line)} |" for line in (cells[0], rule, *cells[1:])] + [""]
            else:
                out.append(f"- {item}")
            before = item
    return "\n".join(out).rstrip() + "\n"


def percent(value: float | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:+.{digits}%}"


def share(value: float | None, digits: int = 1) -> str:
    """不帶正負號的比例。"""
    return "—" if value is None else f"{value:.{digits}%}"


def number(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:,.{digits}f}"


def money(value: float | None) -> str:
    return "—" if value is None else f"{value:,.0f}"


def plain(value: object) -> str:
    """參數值；小數去掉多餘的 0。"""
    return f"{value:g}" if isinstance(value, float) else str(value)


def progress() -> Say:
    """進度走標準錯誤；終端機上只佔一行，導到檔案時一行一筆。"""
    live = sys.stderr.isatty()
    last = ""

    def say(text: str) -> None:
        nonlocal last
        if text == last:
            return
        last = text
        sys.stderr.write(f"\r\033[K{text}" if live else f"{text}\n")
        sys.stderr.flush()

    return say


def clear_progress() -> None:
    if sys.stderr.isatty():
        sys.stderr.write("\r\033[K")
        sys.stderr.flush()
