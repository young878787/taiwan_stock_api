from pathlib import Path

import httpx
import pytest

from kstock.news.__main__ import main
from test_news_fetch import RSS, YAHOO  # 同資料夾共用 fixture 樣本


def _client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=RSS)

    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def test_cli_writes_daily_report_and_rerun_overwrites(tmp_path: Path):
    argv = ["--date", "2026-12-23", "--source", "yahoo"]
    assert main(argv, client=_client(), output_dir=tmp_path) == 0
    path = tmp_path / "2026-12-23.md"
    first = path.read_text(encoding="utf-8")
    assert "台積電法說重點整理" in first
    assert main(argv, client=_client(), output_dir=tmp_path) == 0
    assert path.read_text(encoding="utf-8") == first


def test_cli_dry_run_writes_nothing(tmp_path: Path, capsys):
    assert main(
        ["--date", "2026-12-23", "--source", "yahoo", "--dry-run"],
        client=_client(),
        output_dir=tmp_path,
    ) == 0
    assert list(tmp_path.iterdir()) == []
    assert "# 台股新聞日報 — 2026-12-23" in capsys.readouterr().out


def test_cli_all_sources_fail_returns_1_without_writing(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)
    assert main(
        ["--date", "2026-12-23", "--source", "yahoo"], client=client, output_dir=tmp_path
    ) == 1
    assert list(tmp_path.iterdir()) == []


def test_cli_unknown_source_and_bad_date_are_rejected():
    with pytest.raises(SystemExit):
        main(["--date", "2026-12-23", "--source", "nope"], client=_client())
    with pytest.raises(SystemExit):
        main(["--date", "23/12/2026"], client=_client())


def test_select_sources_unknown_id_message():
    from kstock.news.sources import select_sources

    with pytest.raises(ValueError, match="未知新聞來源"):
        select_sources(["nope"])
    assert select_sources(["yahoo"]) == (YAHOO,)
    # 經濟日報 RSS 實測為空 channel，已移除登記（見 docs/guides/news-daily.md）
    with pytest.raises(ValueError, match="未知新聞來源"):
        select_sources(["udn"])
    assert select_sources(None) == (YAHOO,)
