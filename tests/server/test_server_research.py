"""qlab 報告唯讀檢視：清單、單篇、交易明細；檔名白名單與 symlink。"""

from __future__ import annotations

import pytest
from server_support import (
    assert_contract,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    settings,  # noqa: F401
)

BASE = "/api/v2/research/reports"


def listing(client) -> dict[str, dict]:  # noqa: F811
    return {r["name"]: r for r in client.get(BASE).json()["reports"]}


def test_list_kinds_titles_and_trades(client):  # noqa: F811
    reports = listing(client)
    assert {n: (r["kind"], r["trades"]) for n, r in reports.items()} == {
        "backtest_report.md": ("backtest_report", ["trades_alpha_5d.csv"]),
        "exec_timing_report.md": ("exec_timing_report", []),
        "factor_report.md": ("factor_report", []),
        "oos_backtest_report.md": ("oos_report", ["oos_trades_alpha_5d.csv"]),
    }
    assert reports["backtest_report.md"]["title"] == "fin_factor 台股投組回測報告"
    assert reports["factor_report.md"]["title"] == "factor_report"
    assert reports["backtest_report.md"]["updated_at"].endswith("+08:00")


def test_report_and_csv(client, settings):  # noqa: F811
    report = client.get(f"{BASE}/backtest_report.md").json()
    assert report["markdown"].startswith("# fin_factor") and report["trades"] == ["trades_alpha_5d.csv"]
    csv = client.get(f"{BASE}/backtest_report.md/trades/trades_alpha_5d.csv")
    assert csv.content == (settings.data_dir / "qlab" / "trades_alpha_5d.csv").read_bytes()
    assert csv.headers["content-type"] == "text/csv; charset=utf-8"


def test_no_report_folder(client, settings):  # noqa: F811
    import shutil

    shutil.rmtree(settings.data_dir / "qlab")
    assert client.get(BASE).json() == {"reports": []}
    assert client.get(f"{BASE}/backtest_report.md").status_code == 404


def test_symlinks_and_odd_names_are_ignored(client, settings):  # noqa: F811
    folder = settings.data_dir / "qlab"
    (settings.data_dir / "secret.md").write_text("# 祕密\n", encoding="utf-8")
    (settings.data_dir / "secret.csv").write_text("祕密\n", encoding="utf-8")
    (folder / "leak.md").symlink_to(settings.data_dir / "secret.md")
    (folder / "trades_leak.csv").symlink_to(settings.data_dir / "secret.csv")
    (folder / ".env").write_text("TOKEN=1\n", encoding="utf-8")
    (folder / "inner.md").symlink_to(folder / ".env")
    (folder / "broken.md").symlink_to(folder / "missing.md")
    (folder / "dir.md").mkdir()
    (folder / ".hidden.md").write_text("x", encoding="utf-8")
    (folder / "中文 報告.md").write_text("x", encoding="utf-8")
    (folder / "alias.md").symlink_to(folder / "backtest_report.md")
    reports = listing(client)
    assert set(reports) == {
        "alias.md",
        "backtest_report.md",
        "exec_timing_report.md",
        "factor_report.md",
        "oos_backtest_report.md",
    }
    assert reports["backtest_report.md"]["trades"] == ["trades_alpha_5d.csv"]
    for name in ("leak.md", "inner.md", ".env", ".hidden.md", "dir.md"):
        assert client.get(f"{BASE}/{name}").status_code == 404, name
    assert client.get(f"{BASE}/backtest_report.md/trades/trades_leak.csv").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "..%2Fsecret.md",
        "%2e%2e",
        "%2e%2e%2f%2e%2e%2f.env",
        "backtest_report.md%00",
        "backtest_report.md/trades/..%2Fbacktest_report.md",
        "backtest_report.md/trades/backtest_report.md",
        "backtest_report.md/trades/%2e%2e",
        "factor_report.md/trades/trades_alpha_5d.csv",
    ],
)
def test_traversal_is_404(client, path):  # noqa: F811
    response = client.get(f"{BASE}/{path}")
    assert response.status_code == 404
    assert_contract(response, "api/error")
