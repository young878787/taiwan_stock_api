"""盤中留檔 `data/raw/mis/YYYY-MM-DD.jsonl`：每次請求一行，含失敗的。

- 行數＝當日已用的請求數，重啟後每日上限接著算。
- 成功的行記涵蓋時刻、有變動的快照與沒變動的代碼；依序重播到 `DayBook` 就是當時的狀態。
- 每行另記這一批的檔數、其中正在看的檔數與失敗分類，成功的行再記新焦點等了幾秒；只有數字，不記帳號與清單。
  2026-12-28 以前的行沒有這些欄位，照樣能重播。
- 收盤後補查的行多一個 `closed`（這次查完、不必再查的代碼；失敗時為空）：重播時只當報價，不轉成分K。
- 收盤入庫後由 collector 壓成 `.jsonl.gz`，讀取兩種都接受。
"""

from __future__ import annotations

import gzip
import json
import os
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import astuple, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from kstock.adapters.intraday.mis import Snapshot
from kstock.config.settings import Settings
from kstock.live.bars import Applied, DayBook
from kstock.live.session import closing

_CLOCK = "%H:%M:%S"


def folder(settings: Settings) -> Path:
    return Path(settings.raw_dir) / "mis"


def journal_path(settings: Settings, day: date) -> Path:
    return folder(settings) / f"{day.isoformat()}.jsonl"


@dataclass(frozen=True)
class Restored:
    book: DayBook
    requests: int = 0
    failures: int = 0
    broken_lines: int = 0
    delays: tuple[float, ...] = ()  # 每次成功回應收到時落後快照幾秒；收盤後的不計
    # 以下三項舊行沒有記錄，只統計有記的
    batches: tuple[int, ...] = ()  # 每次請求查幾檔
    focus_waits: tuple[float, ...] = ()  # 新焦點從回報到第一次查到等了幾秒
    failure_kinds: Mapping[str, int] = field(default_factory=dict)  # 失敗分類 → 次數
    closed: frozenset[str] = frozenset()  # 收盤後已補查完的代碼


@dataclass(frozen=True)
class Batch:
    """一批請求的組成。"""

    symbols: int
    focused: int
    after_close: bool = False  # 收盤後補查

    def packed(self, closed: Sequence[str] = ()) -> dict:
        return {"n": self.symbols, "focus": self.focused, **({"closed": list(closed)} if self.after_close else {})}


class Journal:
    """單一寫入者的附加檔；每行寫完就送進核心，程序被中斷最多少最後一行。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open("ab")
        if path.stat().st_size and not _ends_with_newline(path):
            self._file.write(b"\n")  # 上次寫到一半中斷：該行作廢，仍算一次請求

    def success(
        self, at: datetime, elapsed_ms: int, covered: datetime | None, applied: Applied, batch: Batch, waits: Sequence[float] = (),
        closed: Sequence[str] = (),
    ) -> None:
        self._append(
            {
                "at": at.isoformat(timespec="milliseconds"),
                "ms": elapsed_ms,
                **batch.packed(closed),
                **({"waits": [round(w, 1) for w in waits]} if waits else {}),
                "covered": None if covered is None else covered.strftime(_CLOCK),
                "rows": [_pack(s) for s in applied.changed],
                "seen": list(applied.seen),
            }
        )

    def failure(self, at: datetime, elapsed_ms: int, error: str, kind: str, batch: Batch) -> None:
        self._append({"at": at.isoformat(timespec="milliseconds"), "ms": elapsed_ms, **batch.packed(), "error": error, "kind": kind})

    def _append(self, line: dict) -> None:
        self._file.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
        self._file.flush()

    def close(self) -> None:
        self._file.close()


def _ends_with_newline(path: Path) -> bool:
    with path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) == b"\n"


def _pack(snapshot: Snapshot) -> list:
    return [v.strftime(_CLOCK) if isinstance(v, datetime) else v for v in astuple(snapshot)]


def _unpack(row: list, day: date) -> Snapshot:
    symbol, at, price, price_at, *rest = row
    return Snapshot(symbol, _at(day, at), price, None if price_at is None else _at(day, price_at), *rest)


def _at(day: date, clock: str) -> datetime:
    return datetime.combine(day, datetime.strptime(clock, _CLOCK).time())


def _lines(settings: Settings, day: date) -> Iterator[bytes]:
    path = journal_path(settings, day)
    packed = path.with_name(path.name + ".gz")
    if packed.is_file():
        with gzip.open(packed, "rb") as handle:
            yield from handle
    if path.is_file():  # 壓縮後又有新請求（收盤前手動入庫）時，兩個檔接著讀
        with path.open("rb") as handle:
            yield from handle


def exists(settings: Settings, day: date) -> bool:
    path = journal_path(settings, day)
    return path.is_file() or path.with_name(path.name + ".gz").is_file()


def restore(settings: Settings, day: date) -> Restored:
    """重播當日留檔。讀不懂的行略過但計數。"""
    book, requests, failures, broken = DayBook(day), 0, 0, 0
    delays: list[float] = []
    batches: list[int] = []
    waits: list[float] = []
    kinds: Counter[str] = Counter()
    closed: set[str] = set()
    for raw in _lines(settings, day):
        requests += 1
        try:
            line = json.loads(raw)
            if "n" in line:
                batches.append(int(line["n"]))
            waits += map(float, line.get("waits", ()))
            closed.update(line.get("closed", ()))
            if "error" in line:
                failures += 1
                if "kind" in line:
                    kinds[line["kind"]] += 1
            elif line["covered"] is not None:
                covered = _at(day, line["covered"])
                rows = [_unpack(row, day) for row in line["rows"]]
                if "closed" in line:
                    book.close([*rows, *filter(None, map(book.snapshot, line["seen"]))], covered)
                    continue
                book.apply(rows, covered)
                book.cover(line["seen"], covered)
                if covered < closing(day):
                    received = datetime.fromisoformat(line["at"]).replace(tzinfo=None) + timedelta(milliseconds=line["ms"])
                    delays.append((received - covered).total_seconds())
        except (ValueError, KeyError, TypeError):
            broken += 1
    return Restored(
        book, requests, failures, broken, tuple(delays), tuple(batches), tuple(waits), dict(kinds), frozenset(closed)
    )


def compress(settings: Settings, day: date) -> Path | None:
    """把當日留檔壓成 `.gz`（接在既有的後面）；沒有未壓縮的檔時不做事。"""
    path = journal_path(settings, day)
    if not path.is_file():
        return None
    packed = path.with_name(path.name + ".gz")
    data = b"".join(_lines(settings, day))
    tmp = packed.with_name(f".{packed.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(gzip.compress(data))
        os.replace(tmp, packed)
    finally:
        tmp.unlink(missing_ok=True)
    path.unlink()
    return packed
