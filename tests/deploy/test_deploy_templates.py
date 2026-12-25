"""`deploy/` 範本、安裝腳本與程式的一致性（不需要 systemd）。"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from kstock.backtest.worker.service import GRACE_S
from kstock.config.settings import PROJECT_ROOT
from kstock.daemon.service import HEARTBEAT_INTERVAL, STOP_TIMEOUT_S, TICK_S
from kstock.server.app import create_app

DEPLOY = PROJECT_ROOT / "deploy"
UNITS = ("kstock-collector.service", "kstock-api.service", "kstock-backtest.service")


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


@pytest.mark.parametrize("name", UNITS)
def test_units_recover_forever_and_start_at_boot(name):
    doc = unit(name)
    service = doc["Service"]
    assert doc["Unit"]["StartLimitIntervalSec"] == "0", "連續重啟後不得永久停住"
    assert (service["Restart"], service["RestartSec"]) == ("always", "10")
    assert service["EnvironmentFile"] == "@KSTOCK_ROOT@/.env"
    assert service["Environment"] in ("TZ=Asia/Taipei", "PYTHONFAULTHANDLER=1")
    assert service["ExecStart"].startswith("@KSTOCK_ROOT@/.venv/bin/python -m kstock.")
    assert service["NoNewPrivileges"] == "yes"
    assert service["ReadWritePaths"] == "@KSTOCK_DATA_DIR@"
    # polars 啟動時的 CPU 偵測要可寫可執行記憶體，開了會直接起不來（2026-12-22 演練）
    assert "MemoryDenyWriteExecute" not in service
    # 使用者層服務：multi-user.target 不存在，這幾項沒有權限做，寫了會以 218/CAPABILITIES 起不來
    assert doc["Install"]["WantedBy"] == "default.target"
    assert not {"User", "PrivateDevices", "ProtectKernelModules", "ProtectKernelLogs", "ProtectClock"} & service.keys()


def test_collector_watchdog_and_stop_timeouts_fit_the_daemon():
    service = unit("kstock-collector.service")["Service"]
    assert (service["Type"], service["NotifyAccess"]) == ("notify", "main")
    worst_gap = HEARTBEAT_INTERVAL.total_seconds() + TICK_S
    assert int(service["WatchdogSec"]) >= 2 * worst_gap, "心跳間隔的兩倍以內會誤殺"
    assert int(service["TimeoutStopSec"]) > STOP_TIMEOUT_S, "systemd 不得早於 daemon 的停機寬限動手"


def test_api_listens_locally():
    service = unit("kstock-api.service")["Service"]
    assert re.search(r"--host (\S+) --port (\d+)", service["ExecStart"]).groups() == ("127.0.0.1", "8010")


@pytest.mark.parametrize("name", ["kstock-api.service", "kstock-backtest.service"])
def test_only_the_collector_writes_the_market_files(name):
    assert unit(name)["Service"]["ReadOnlyPaths"].split() == ["-@KSTOCK_DATA_DIR@/normalized", "-@KSTOCK_DATA_DIR@/serve"]


def test_backtest_worker_yields_to_the_terminal_and_reports_being_killed():
    service = unit("kstock-backtest.service")["Service"]
    assert (service["MemoryMax"], service["MemorySwapMax"]) == ("5G", "0"), "超過上限要立刻終止，不得先用 swap 拖慢整台機器"
    assert int(service["Nice"]) > 0 and int(service["CPUWeight"]) < 100
    assert service["ExecStopPost"] == service["ExecStart"] + " --recover"
    assert int(service["TimeoutStopSec"]) > GRACE_S, "停止時要等得到執行中的工作在檢查點停下"
    assert "NUMBA_CACHE_DIR=@KSTOCK_DATA_DIR@/run/numba" in (DEPLOY / "kstock-backtest.service").read_text(encoding="utf-8")


def test_api_refuses_other_addresses_without_a_certificate(test_settings):
    with pytest.raises(ValueError, match="KSTOCK_TLS_CERT"):
        create_app(test_settings, host="0.0.0.0")


# ── install.sh ──


def test_install_script_is_executable():
    """手冊寫的是直接執行 `deploy/install.sh`。"""
    assert os.access(DEPLOY / "install.sh", os.X_OK)


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def site(tmp_path):
    """假的 repo 與指令：每個被叫到的外部指令記一行到 `calls`，不碰真正的 systemd。"""
    root, bin_dir, calls = tmp_path / "repo", tmp_path / "bin", tmp_path / "calls"
    (root / "deploy").mkdir(parents=True)
    (root / ".venv" / "bin").mkdir(parents=True)
    bin_dir.mkdir()
    for name in ("install.sh", *UNITS):
        (root / "deploy" / name).write_bytes((DEPLOY / name).read_bytes())
    (root / ".env").write_text("KSTOCK_DB_PASSWORD=x\n")
    (root / ".env").chmod(0o600)
    _stub(root / ".venv" / "bin" / "python", f"""
echo "python $*" >> {calls}
case "$*" in
  *data_dir*) echo {root}/data ;;
  *tls_cert*) echo http ;;
  *"user list"*) [ -z "$BROKEN_DB" ] || {{ echo '錯誤：資料庫連不上' >&2; exit 2; }} ;;
esac""")
    for name in ("pnpm", "systemctl", "curl"):
        _stub(bin_dir / name, f'echo "{name} $*" >> {calls}\n[ "$FAIL" != "{name} $1 $2 $3" ]')
    _stub(bin_dir / "systemd-analyze", f'echo "systemd-analyze" >> {calls}')
    _stub(bin_dir / "loginctl", "echo yes")

    def run(*args: str, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
        calls.write_text("")
        full = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"), "USER": "tester", **env}
        done = subprocess.run(["bash", root / "deploy" / "install.sh", *args], env=full, capture_output=True, text=True, timeout=30)
        return done, calls.read_text().splitlines()

    run.root, run.units = root, tmp_path / "home" / ".config" / "systemd" / "user"
    return run


def test_install_builds_then_installs_then_restarts_then_checks(site):
    done, calls = site()
    assert done.returncode == 0, done.stderr
    order = ["python -m kstock.ops user list", "systemd-analyze", "pnpm -C web build", "systemctl --user daemon-reload",
             f"systemctl --user enable {' '.join(UNITS)}", f"systemctl --user restart {' '.join(UNITS)}",
             "curl -fsSk -o /dev/null --max-time 5 http://localhost:8010/", "python -m kstock.ops status"]
    assert [c for c in calls if c in order] == order
    for name in UNITS:
        text = (site.units / name).read_text()
        assert "@KSTOCK" not in text and f"ReadWritePaths={site.root}/data\n" in text


def test_check_changes_nothing(site):
    done, calls = site("--check")
    assert done.returncode == 0 and not site.units.exists()
    assert not [c for c in calls if c.startswith(("pnpm", "systemctl"))]


@pytest.mark.parametrize(
    ("prepare", "env", "reason"),
    [
        (lambda s: (s.root / ".env").unlink(), {}, "沒有 .env"),
        (lambda s: (s.root / ".env").chmod(0o644), {}, "chmod 600"),
        (lambda s: (s.root / ".venv" / "bin" / "python").unlink(), {}, "uv sync"),
        (lambda s: None, {"BROKEN_DB": "1"}, "資料庫連不上"),
        (lambda s: None, {"FAIL": "pnpm -C web build"}, ""),
    ],
)
def test_nothing_is_replaced_when_a_precondition_or_the_build_fails(site, prepare, env, reason):
    prepare(site)
    done, calls = site(**env)
    assert done.returncode != 0 and reason in done.stderr
    assert not site.units.exists() and not [c for c in calls if c.startswith("systemctl")]


def test_live_quotes_are_not_silently_switched_off(site):
    """舊版把盤中行情開關寫在 unit 裡。"""
    site.units.mkdir(parents=True)
    old = "Environment=KSTOCK_LIVE_SOURCE=mis\n"
    (site.units / "kstock-api.service").write_text(old)
    done, _ = site()
    assert done.returncode != 0 and "KSTOCK_LIVE_SOURCE=mis" in done.stderr
    assert (site.units / "kstock-api.service").read_text() == old
    with (site.root / ".env").open("a") as env:
        env.write("KSTOCK_LIVE_SOURCE=mis\n")
    assert site()[0].returncode == 0


# ── env.example ──


def _env_lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]


def test_env_example_parses_under_systemd_and_holds_no_secrets():
    values = {}
    for line in _env_lines(DEPLOY / "env.example"):
        # systemd 的 EnvironmentFile 不認 export，行尾註解會變成值的一部分
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*=[^#]*", line), line
        key, _, value = line.partition("=")
        values[key] = value
    for secret in ("KSTOCK_DB_PASSWORD", "KSTOCK_ALERT_WEBHOOK", "FINMIND_TOKEN", "FUGLE_API_KEY"):
        assert values[secret] == "", secret


def test_env_keys_are_the_ones_the_programs_read():
    source = (PROJECT_ROOT / "src" / "kstock" / "config" / "settings.py").read_text(encoding="utf-8")
    prefixed = {f"KSTOCK_DB_{name}" for name in ("HOST", "PORT", "NAME", "USER", "PASSWORD")} | {"KSTOCK_TLS_CERT", "KSTOCK_TLS_KEY"}
    for line in _env_lines(DEPLOY / "env.example"):
        key = line.partition("=")[0]
        assert f'"{key}"' in source or key in prefixed, f"{key} 沒有任何程式讀它"
