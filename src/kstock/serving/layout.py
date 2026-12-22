"""`serve_dir` 的版式、原子寫入、增量指紋（manifest）與舊分塊清理。

    bars/daily/{symbol}.{tail|hist}.{hash}.kbr(.br)   內容定址、不可變
    meta/{symbol}.json                                 分塊寫好之後才換
    symbols.json
    manifest.json                                      每檔指紋與分塊、已汰換分塊的汰換時間
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import brotli

from kstock.obs import now_taipei
from kstock.serving.catalog import SYMBOL_PATTERN

URL_PREFIX = "/serve/"
BARS_DIR = "bars/daily"
# 瀏覽器可能剛拿到舊 meta，被汰換的分塊再留一段時間
RETENTION = timedelta(days=7)
_MANIFEST_VERSION = 1


def dumps(doc: dict) -> bytes:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_if_changed(path: Path, data: bytes) -> bool:
    if path.is_file() and path.read_bytes() == data:
        return False
    write_atomic(path, data)
    return True


def meta_path(serve_dir: Path, symbol: str) -> Path:
    return Path(serve_dir) / "meta" / f"{symbol}.json"


def symbols_path(serve_dir: Path) -> Path:
    return Path(serve_dir) / "symbols.json"


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None


def load_meta(serve_dir: Path, symbol: str) -> dict | None:
    """契約 `symbol_meta.schema.json`；沒有這檔（或代碼格式不合）回 None。"""
    if not SYMBOL_PATTERN.fullmatch(symbol):
        return None
    return _read_json(meta_path(serve_dir, symbol))


def load_symbols(serve_dir: Path) -> dict | None:
    """契約 `symbol_list.schema.json`；尚未建置回 None。"""
    return _read_json(symbols_path(serve_dir))


def chunk_url(name: str) -> str:
    return f"{URL_PREFIX}{BARS_DIR}/{name}"


def chunk_files(serve_dir: Path, name: str) -> tuple[Path, Path]:
    """（原始檔, brotli 預壓檔）。"""
    folder = Path(serve_dir) / BARS_DIR
    return folder / name, folder / f"{name}.br"


def ensure_chunk(serve_dir: Path, name: str, content: bytes) -> tuple[int, bool]:
    """檔名即內容雜湊，兩個檔都在就不重寫。回傳（br 大小, 是否寫了檔）。"""
    raw, compressed = chunk_files(serve_dir, name)
    if raw.is_file() and compressed.is_file():
        return compressed.stat().st_size, False
    packed = brotli.compress(content, quality=11)
    write_atomic(raw, content)
    write_atomic(compressed, packed)
    return len(packed), True


@dataclass
class Manifest:
    # 代碼 → {"fingerprint": str, "files": {檔名: br bytes}}
    symbols: dict[str, dict] = field(default_factory=dict)
    # 檔名 → 汰換時間（ISO 8601，台北）
    retired: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, serve_dir: Path) -> Manifest | None:
        """沒有、壞掉或版本不同回 None（呼叫端改做全量檢查）。"""
        try:
            doc = _read_json(Path(serve_dir) / "manifest.json")
        except ValueError:
            return None
        if not doc or doc.get("version") != _MANIFEST_VERSION:
            return None
        return cls(doc["symbols"], doc["retired"])

    def save(self, serve_dir: Path) -> None:
        doc = {
            "version": _MANIFEST_VERSION,
            "symbols": dict(sorted(self.symbols.items())),
            "retired": dict(sorted(self.retired.items())),
        }
        write_if_changed(Path(serve_dir) / "manifest.json", dumps(doc))

    def sweep(self, serve_dir: Path) -> int:
        """登記新汰換的分塊、刪除超過保留期者；回傳刪除的分塊數。"""
        folder = Path(serve_dir) / BARS_DIR
        on_disk = {p.name.removesuffix(".br") for p in folder.glob("*.kbr*")}
        current = {name for entry in self.symbols.values() for name in entry["files"]}
        now = now_taipei()
        removed = 0
        self.retired = {n: t for n, t in self.retired.items() if n in on_disk and n not in current}
        for name in on_disk - current:
            since = datetime.fromisoformat(self.retired.setdefault(name, now.isoformat()))
            if now - since <= RETENTION or self._referenced_by_meta(serve_dir, name):
                continue
            for path in chunk_files(serve_dir, name):
                path.unlink(missing_ok=True)
            del self.retired[name]
            removed += 1
        return removed

    @staticmethod
    def _referenced_by_meta(serve_dir: Path, name: str) -> bool:
        """最後一道防線：manifest 遺失或某檔持續建置失敗時，meta 仍指著的分塊不刪。"""
        meta = load_meta(serve_dir, name.split(".", 1)[0])
        return bool(meta) and chunk_url(name) in {c["url"] for c in meta["chunks"]}
