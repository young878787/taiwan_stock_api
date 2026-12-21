"""契約測試共用：路徑、Schema 註冊表、參考實作模組載入（模組名唯一，避免與 tests/conftest.py 撞名）。

contracts/tools 不在套件路徑上（正式程式不得 import，rule: contract-tools-not-imported）；
只有測試把它加進 sys.path 以取用參考實作。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "contracts"
TOOLS = CONTRACTS / "tools"
EXAMPLES = CONTRACTS / "examples"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def schema_files() -> list[Path]:
    return sorted(CONTRACTS.glob("*.schema.json")) + sorted((CONTRACTS / "api").glob("*.schema.json"))


def build_registry() -> Registry:
    resources = []
    for path in schema_files():
        doc = load_json(path)
        resources.append((doc["$id"], Resource.from_contents(doc)))
    return Registry().with_resources(resources)


def validator_for(path: Path, registry: Registry) -> Draft202012Validator:
    return Draft202012Validator(
        load_json(path), registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def example_dir(schema_path: Path) -> Path:
    """contracts/x.schema.json → examples/x/；contracts/api/y.schema.json → examples/api/y/。"""
    stem = schema_path.name.removesuffix(".schema.json")
    rel = schema_path.parent.relative_to(CONTRACTS)
    return EXAMPLES / rel / stem
