"""HB-13 文件一致性（docs/guides/hard-boundaries.md）。

檢查：ADR 索引與檔案相符；ADR 索引與硬邊界表引用的規則／測試／腳本存在；
每條專案 ast-grep 規則都有規則測試並登錄在硬邊界表；相對連結有效；contracts/ 的 JSON 可解析。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DECISIONS = ROOT / "docs" / "decisions"
HARD_BOUNDARIES = ROOT / "docs" / "guides" / "hard-boundaries.md"
REF_RE = re.compile(r"`(rule|test|script):([^`]+)`")
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
FENCE_RE = re.compile(r"```.*?```", re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def _rule_ids() -> set[str]:
    ids = set()
    for path in (ROOT / "rules").glob("*.yml"):
        match = re.search(r"^id:\s*(\S+)", path.read_text(encoding="utf-8"), re.M)
        assert match, f"{path} 缺少 id"
        ids.add(match.group(1))
    return ids


def _synced_rule_ids() -> set[str]:
    """lint-sync.sha256 列出的是工具箱同步的通用規則。"""
    text = (ROOT / "lint-sync.sha256").read_text(encoding="utf-8")
    return {Path(p).stem for p in re.findall(r"\s(rules/\S+\.yml)$", text, re.M)}


def _check_refs(text: str, where: str) -> list[str]:
    rules = _rule_ids()
    missing = []
    for kind, value in REF_RE.findall(text):
        if kind == "rule" and value not in rules:
            missing.append(f"{where}: rule:{value} 不存在於 rules/")
        if kind in ("test", "script") and not (ROOT / value).exists():
            missing.append(f"{where}: {kind}:{value} 路徑不存在")
    return missing


def test_adr_index_matches_files():
    files = {p.name for p in DECISIONS.glob("[0-9][0-9][0-9][0-9]-*.md")}
    indexed = set(re.findall(r"\]\((\d{4}-[a-z0-9-]+\.md)\)", (DECISIONS / "README.md").read_text(encoding="utf-8")))
    assert files == indexed, f"只有檔案：{sorted(files - indexed)}；只有索引：{sorted(indexed - files)}"


def test_adr_numbers_unique_and_sequential():
    numbers = sorted(int(p.name[:4]) for p in DECISIONS.glob("[0-9][0-9][0-9][0-9]-*.md"))
    assert numbers == list(range(1, len(numbers) + 1)), f"ADR 編號須連續且不重複：{numbers}"


def test_adr_index_references_exist():
    # 只檢查索引表的列（`| [NNNN](...)`）；「引用寫法」範例表的示範值不算
    text = (DECISIONS / "README.md").read_text(encoding="utf-8")
    rows = "\n".join(line for line in text.splitlines() if re.match(r"^\| \[\d{4}\]", line))
    assert _check_refs(rows, "decisions/README.md") == []


def test_hard_boundary_references_exist():
    assert _check_refs(HARD_BOUNDARIES.read_text(encoding="utf-8"), "hard-boundaries.md") == []


def test_every_rule_has_rule_test():
    tests = {p.name.removesuffix("-test.yml") for p in (ROOT / "rule-tests").glob("*-test.yml")}
    assert _rule_ids() - tests == set(), "下列規則缺少 rule-tests/<id>-test.yml"


def test_every_project_rule_registered_in_hard_boundaries():
    registered = {value for kind, value in REF_RE.findall(HARD_BOUNDARIES.read_text(encoding="utf-8")) if kind == "rule"}
    unregistered = _rule_ids() - registered
    assert unregistered == set(), f"規則未登錄在 docs/guides/hard-boundaries.md：{sorted(unregistered)}"
    assert _synced_rule_ids() <= _rule_ids(), "lint-sync.sha256 列出的同步規則不見了"


def _markdown_files() -> list[Path]:
    files = [ROOT / name for name in ("AGENTS.md", "ARCHITECTURE.md", "README.md") if (ROOT / name).exists()]
    files += [p for p in (ROOT / "docs").rglob("*.md") if "reference" not in p.relative_to(ROOT / "docs").parts]
    return files


@pytest.mark.parametrize("path", _markdown_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(path: Path):
    text = INLINE_CODE_RE.sub("", FENCE_RE.sub("", path.read_text(encoding="utf-8")))
    broken = []
    for target in LINK_RE.findall(text):
        if re.match(r"^[a-z]+:", target) or target.startswith("#"):
            continue
        if not (path.parent / target.split("#", 1)[0]).exists():
            broken.append(target)
    assert broken == [], f"{path.relative_to(ROOT)} 有失效的相對連結：{broken}"


def test_contracts_json_parse():
    contracts = ROOT / "contracts"
    for path in contracts.rglob("*.json") if contracts.exists() else []:
        json.loads(path.read_text(encoding="utf-8"))
