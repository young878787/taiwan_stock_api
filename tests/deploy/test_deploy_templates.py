"""`deploy/` 範本與程式的一致性（不需要 systemd 或 Caddy）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from kstock.config.settings import PROJECT_ROOT
from kstock.daemon.service import HEARTBEAT_INTERVAL, STOP_TIMEOUT_S, TICK_S
from kstock.server.routers import serve

DEPLOY = PROJECT_ROOT / "deploy"
CADDYFILE = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")


def unit(name: str) -> dict[str, dict[str, str]]:
    """unit 檔 → {區段: {鍵: 值}}；同鍵重複時取最後一個（systemd 的行為）。"""
    sections: dict[str, dict[str, str]] = {}
    for line in (DEPLOY / name).read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            current = sections.setdefault(line.strip("[]"), {})
        elif line and not line.startswith("#"):
            key, _, value = line.partition("=")
            current[key] = value
    return sections


@pytest.mark.parametrize("name", ["kstock-collector.service", "kstock-api.service"])
def test_units_recover_forever_and_run_unprivileged(name):
    doc = unit(name)
    service = doc["Service"]
    assert doc["Unit"]["StartLimitIntervalSec"] == "0", "連續重啟後不得永久停住"
    assert (service["Restart"], service["RestartSec"]) == ("always", "10")
    assert service["User"] == "@KSTOCK_USER@"
    assert service["EnvironmentFile"] == "@KSTOCK_ROOT@/.env"
    assert service["Environment"] in ("TZ=Asia/Taipei", "PYTHONFAULTHANDLER=1")
    assert service["ExecStart"].startswith("@KSTOCK_ROOT@/.venv/bin/python -m kstock.")
    assert (service["ProtectSystem"], service["NoNewPrivileges"], service["PrivateTmp"]) == ("strict", "yes", "yes")
    assert service["ReadWritePaths"] == "@KSTOCK_DATA_DIR@"
    # polars 啟動時的 CPU 偵測要可寫可執行記憶體，開了會直接起不來（2026-12-22 演練）
    assert "MemoryDenyWriteExecute" not in service


def test_news_daily_units_are_oneshot_timer_prepared_not_enabled():
    service = unit("kstock-news-daily.service")["Service"]
    assert service["Type"] == "oneshot"
    assert service["ExecStart"] == "@KSTOCK_ROOT@/.venv/bin/python -m kstock.news"
    assert service["User"] == "@KSTOCK_USER@"
    assert service["Environment"] == "TZ=Asia/Taipei"
    assert "@KSTOCK_ROOT@/docs/news" in service["ReadWritePaths"]
    assert "Restart" not in service  # oneshot 不重啟；失敗由 timer 隔日再觸發
    timer = unit("kstock-news-daily.timer")["Timer"]
    assert timer["OnCalendar"] == "*-*-* 09:30:00"
    assert timer["Persistent"] == "true"
    assert timer["Unit"] == "kstock-news-daily.service"


def test_collector_watchdog_and_stop_timeouts_fit_the_daemon():
    service = unit("kstock-collector.service")["Service"]
    assert (service["Type"], service["NotifyAccess"]) == ("notify", "main")
    worst_gap = HEARTBEAT_INTERVAL.total_seconds() + TICK_S
    assert int(service["WatchdogSec"]) >= 2 * worst_gap, "心跳間隔的兩倍以內會誤殺"
    assert int(service["TimeoutStopSec"]) > STOP_TIMEOUT_S, "systemd 不得早於 daemon 的停機寬限動手"


def test_api_listens_where_caddy_forwards_and_cannot_write_the_originals():
    service = unit("kstock-api.service")["Service"]
    listen = re.search(r"--host (\S+) --port (\d+)", service["ExecStart"])
    assert listen.group(1) == "127.0.0.1"
    assert f"reverse_proxy 127.0.0.1:{listen.group(2)}" in CADDYFILE
    assert service["ReadOnlyPaths"].split() == ["-@KSTOCK_DATA_DIR@/normalized", "-@KSTOCK_DATA_DIR@/serve"]


def test_caddy_serves_exactly_the_chunk_names_the_api_accepts():
    pattern = re.search(r"path_regexp (\S+)", CADDYFILE).group(1)
    assert pattern == f"^/bars/daily/{serve._CHUNK.pattern}$"
    good = "/bars/daily/00679B.hist.0123456789abcdef.kbr"
    assert re.match(pattern, good)
    for bad in (f"{good}.br", "/manifest.json", "/meta/2330.json", "/bars/daily/../../meta/2330.json"):
        assert not re.match(pattern, bad), bad


def test_caddy_injects_the_token_behind_basic_auth_and_hides_metrics():
    assert re.search(r"^\tbasic_auth \{$", CADDYFILE, re.M)
    assert 'header_up Authorization "Bearer {env.KSTOCK_API_TOKEN}"' in CADDYFILE
    assert "header_up Host" not in CADDYFILE, "後端比對 Origin 與 Host，不得改寫"
    assert re.search(r"handle @metrics \{\s*respond 404", CADDYFILE)


def _env_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]


@pytest.mark.parametrize("name", ["env.example", "caddy.env.example"])
def test_env_examples_parse_under_systemd_and_hold_no_secrets(name):
    values = {}
    for line in _env_lines(DEPLOY / name):
        # systemd 的 EnvironmentFile 不認 export，行尾註解會變成值的一部分
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*=[^#]*", line), line
        key, _, value = line.partition("=")
        values[key] = value
    for secret in ("KSTOCK_API_TOKEN", "KSTOCK_ALERT_WEBHOOK", "KSTOCK_BASIC_HASH", "FINMIND_TOKEN"):
        assert values.get(secret, "") == "", secret


def test_env_keys_are_the_ones_the_programs_read():
    source = (PROJECT_ROOT / "src" / "kstock" / "config" / "settings.py").read_text(encoding="utf-8")
    for line in _env_lines(DEPLOY / "env.example"):
        key = line.partition("=")[0]
        assert f'"{key}"' in source, f"{key} 沒有任何程式讀它"


def test_every_caddy_variable_is_documented():
    used = set(re.findall(r"\{(?:\$|env\.)([A-Z_]+)", CADDYFILE))
    example = (DEPLOY / "caddy.env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^(?:# )?([A-Z_]+)=", example, re.M))
    assert used <= documented, used - documented
