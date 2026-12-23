"""kstock.obs 日誌：分類切檔、跨午夜換檔、事件契約、執行脈絡、等級與多執行緒。"""

from __future__ import annotations

import io
import json
import logging
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator

from kstock.config.settings import PROJECT_ROOT, Settings
from kstock.obs import (
    TAIPEI,
    UpstreamSchemaChanged,
    current_context,
    get_logger,
    log_event,
    new_run_id,
    now_taipei,
    request_context,
    run_context,
    setup_logging,
    shutdown_logging,
)

SCHEMA = json.loads((PROJECT_ROOT / "contracts" / "log_event.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
CATEGORIES = SCHEMA["properties"]["category"]["enum"]


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


class Logs:
    def __init__(self, root: Path, clock: FakeClock, stream: io.StringIO) -> None:
        self.root, self.clock, self.stream = root, clock, stream

    def read(self, category: str, day: str = "2026-12-22") -> list[dict]:
        path = self.root / category / f"{category}-{day}.jsonl"
        if not path.exists():
            return []
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for event in events:
            VALIDATOR.validate(event)
            assert event["logger"].split(".")[1] == event["category"] == category
        return events


@pytest.fixture
def make_logs(tmp_path, monkeypatch):
    for name in ("KSTOCK_LOG_DIR", "KSTOCK_LOG_LEVEL", "KSTOCK_LOG_LEVELS"):
        monkeypatch.delenv(name, raising=False)

    def _make(**overrides) -> Logs:
        settings = Settings(data_dir=tmp_path / "data", **overrides)
        clock = FakeClock(datetime(2026, 12, 22, 14, 30, 5, 123456, tzinfo=TAIPEI))
        stream = io.StringIO()
        setup_logging(settings, clock=clock, stream=stream)
        return Logs(settings.log_dir, clock, stream)

    yield _make
    shutdown_logging()


@pytest.fixture
def logs(make_logs):
    return make_logs()


@pytest.mark.parametrize("category", CATEGORIES)
def test_each_category_writes_its_own_file(logs, category):
    log_event(get_logger(category, "mod"), "INFO", "something_done", "完成")
    [event] = logs.read(category)
    assert event["logger"] == f"kstock.{category}.mod"
    assert event["event"] == "something_done"
    assert event["msg"] == "完成"
    assert event["ts"] == "2026-12-22T14:30:05.123+08:00"


def test_unknown_category_or_module_rejected():
    with pytest.raises(ValueError):
        get_logger("misc")
    with pytest.raises(ValueError):
        get_logger("ingest", "Bad Name")


def test_midnight_rotates_file(logs):
    log = get_logger("scheduler")
    logs.clock.now = datetime(2026, 12, 22, 23, 59, 59, 999000, tzinfo=TAIPEI)
    log_event(log, "INFO", "before_midnight")
    logs.clock.now += timedelta(milliseconds=2)
    log_event(log, "INFO", "after_midnight")
    assert [e["event"] for e in logs.read("scheduler", "2026-12-22")] == ["before_midnight"]
    assert [e["event"] for e in logs.read("scheduler", "2026-12-23")] == ["after_midnight"]


def test_clock_in_other_timezone_is_converted_to_taipei(logs):
    logs.clock.now = datetime(2026, 12, 22, 17, 0, tzinfo=timezone.utc)
    log_event(get_logger("api"), "INFO", "x")
    [event] = logs.read("api", "2026-12-23")
    assert event["ts"] == "2026-12-23T01:00:00.000+08:00"


def test_now_taipei():
    fixed = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    assert now_taipei(lambda: fixed).isoformat() == "2026-01-01T08:00:00+08:00"
    assert now_taipei().utcoffset() == timedelta(hours=8)
    with pytest.raises(ValueError):
        now_taipei(lambda: datetime(2026, 1, 1))


def test_known_fields_and_unknown_go_to_extra(logs):
    log_event(
        get_logger("ingest", "twse"),
        "INFO",
        "fetch_done",
        "ok",
        source="twse",
        rows=1082,
        duration_ms=842.5,
        symbol="2330",
        trade_date=date(2026, 12, 22),
        payload_path=Path("data/logs/payloads/r1/x.json.gz"),
        rows_prev=1081,
        extra={"url": "u", "when": date(2026, 1, 1), "ratio": float("nan")},
    )
    [event] = logs.read("ingest")
    assert (event["source"], event["rows"], event["duration_ms"], event["symbol"]) == ("twse", 1082, 842.5, "2330")
    assert event["trade_date"] == "2026-12-22"
    assert event["payload_path"] == "data/logs/payloads/r1/x.json.gz"
    assert event["extra"] == {"url": "u", "when": "2026-01-01", "ratio": "nan", "rows_prev": 1081}


def test_values_violating_the_contract_are_moved_to_extra(logs):
    log_event(
        get_logger("ingest"),
        "INFO",
        "Bad Event",
        source="yahoo",
        rows=-1,
        duration_ms="fast",
        trade_date="2026-13-40",
        job="Not A Job",
        error_type="oops",
    )
    [event] = logs.read("ingest")
    assert event["event"] == "log"
    assert event["extra"] == {
        "event_raw": "Bad Event",
        "source": "yahoo",
        "rows": -1,
        "duration_ms": "fast",
        "trade_date": "2026-13-40",
        "job": "Not A Job",
        "error_type": "oops",
    }


def test_plain_stdlib_calls_still_satisfy_contract(logs):
    get_logger("quality").info("剩 %d 檔", 3)
    get_logger("quality").warning("x", extra={"event": "gate_near_limit", "rows": 5})
    first, second = logs.read("quality")
    assert (first["event"], first["msg"]) == ("log", "剩 3 檔")
    assert (second["event"], second["rows"]) == ("gate_near_limit", 5)


def test_non_category_kstock_logger_is_not_lost(logs):
    logging.getLogger("kstock.adapters.finmind").warning("舊式 logger")
    [event] = logs.read("scheduler")
    assert event["logger"] == "kstock.scheduler.unrouted"
    assert event["extra"]["logger_name"] == "kstock.adapters.finmind"


def test_error_without_type_is_bug_and_exception_is_classified(logs):
    log = get_logger("ingest", "twse")
    log.error("壞了")
    try:
        raise httpx.ConnectError("refused")
    except httpx.ConnectError:
        log.exception("連線失敗", extra={"event": "fetch_failed"})
    try:
        raise UpstreamSchemaChanged("欄名不符", payload_path=Path("p/twse-x.json.gz"))
    except UpstreamSchemaChanged as exc:
        log_event(log, "CRITICAL", "parse_failed", "解析失敗", exc_info=exc)
    bug, network, schema = logs.read("ingest")
    assert bug["error_type"] == "bug" and "exc" not in bug
    assert network["error_type"] == "network" and "ConnectError: refused" in network["exc"]
    assert schema["error_type"] == "upstream_schema_changed"
    assert schema["payload_path"] == "p/twse-x.json.gz"
    assert "Traceback" in schema["exc"]


def test_run_and_request_context(logs):
    log = get_logger("ingest")
    with run_context(job="prices", trade_date=date(2026, 12, 22)) as run_id:
        log_event(log, "INFO", "outer")
        with request_context() as request_id:
            assert current_context()["run_id"] == run_id
            assert current_context()["request_id"] == request_id
            with run_context(job="serving_rebuild", run_id="r-inner"):
                log_event(log, "INFO", "inner")
        log_event(log, "INFO", "back")
    log_event(log, "INFO", "outside")
    outer, inner, back, outside = logs.read("ingest")
    assert (outer["run_id"], outer["job"], outer["trade_date"]) == (run_id, "prices", "2026-12-22")
    assert (inner["run_id"], inner["job"], inner["request_id"]) == ("r-inner", "serving_rebuild", request_id)
    assert (back["run_id"], back["job"]) == (run_id, "prices")
    assert not {"run_id", "job", "request_id", "trade_date"} & outside.keys()


def test_new_run_id_is_unique_and_path_safe():
    now = datetime(2026, 12, 22, 14, 30, tzinfo=TAIPEI)
    ids = {new_run_id("prices", now=now) for _ in range(200)}
    assert len(ids) == 200
    assert all(i.startswith("r-20261222-prices-") and "/" not in i for i in ids)
    assert new_run_id().startswith("r-")


def test_threads_keep_their_own_context_and_lines_stay_whole(logs):
    log = get_logger("ingest", "worker")
    barrier = threading.Barrier(8)

    def work(n: int) -> None:
        with run_context(job="prices", run_id=f"r-{n}"):
            barrier.wait(timeout=10)
            for i in range(100):
                log_event(log, "INFO", "tick", "長" * 3000, rows=i, worker=n)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    events = logs.read("ingest")
    assert len(events) == 800
    assert all(e["run_id"] == f"r-{e['extra']['worker']}" for e in events)


def test_console_only_gets_warning_and_above_on_one_line(logs):
    log = get_logger("ingest", "twse")
    log_event(log, "INFO", "quiet", "不該出現")
    with run_context(job="prices", run_id="r-9"):
        log_event(log, "WARNING", "loud", "第一行\n第二行")
    [line] = logs.stream.getvalue().splitlines()
    assert "WARNING" in line and "ingest.twse" in line and "loud" in line
    assert "第一行 第二行" in line and "run_id=r-9" in line


def test_level_and_per_category_override(make_logs):
    logs = make_logs(log_level="WARNING", log_levels="ingest:DEBUG, api:ERROR")
    for category in ("ingest", "api", "serving", "audit", "alert"):
        log = get_logger(category)
        log.debug("d")
        log.info("i")
        log.warning("w")
    assert [e["level"] for e in logs.read("ingest")] == ["DEBUG", "INFO", "WARNING"]
    assert logs.read("api") == []
    assert [e["level"] for e in logs.read("serving")] == ["WARNING"]
    # audit／alert 永久紀錄：至少收 INFO，不受全域等級影響
    assert [e["level"] for e in logs.read("audit")] == ["INFO", "WARNING"]
    assert [e["level"] for e in logs.read("alert")] == ["INFO", "WARNING"]


@pytest.mark.parametrize(
    "overrides",
    [{"log_level": "LOUD"}, {"log_levels": "ingest=DEBUG"}, {"log_levels": "nope:DEBUG"}],
)
def test_bad_level_config_fails_loudly(make_logs, overrides):
    with pytest.raises(ValueError):
        make_logs(**overrides)


def test_setup_twice_does_not_duplicate_and_shutdown_restores(make_logs):
    make_logs()
    logs = make_logs()
    log_event(get_logger("api"), "WARNING", "once")
    assert len(logs.read("api")) == 1
    assert len(logs.stream.getvalue().splitlines()) == 1
    shutdown_logging()
    log_event(get_logger("api"), "INFO", "after_shutdown")
    assert len(logs.read("api")) == 1


def test_write_failure_never_raises_nor_leaks(make_logs, tmp_path, capsys):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    make_logs(log_dir=blocker, finmind_token="leak-me-123456")
    get_logger("ingest").error("token leak-me-123456")
    err = capsys.readouterr().err
    assert "日誌寫入失敗" in err
    assert "leak-me-123456" not in err


def test_without_setup_no_file_no_exception_and_masked(tmp_path):
    code = (
        "from kstock.obs import get_logger, log_event, run_context\n"
        "log = get_logger('ingest')\n"
        "with run_context(job='prices'):\n"
        "    log_event(log, 'INFO', 'quiet')\n"
        "    log.warning('url https://x.test/?token=abcdef123456')\n"
    )
    env = {"PYTHONPATH": str(PROJECT_ROOT / "src"), "KSTOCK_DATA_DIR": str(tmp_path / "data"), "PATH": ""}
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert "token=***" in done.stderr and "abcdef123456" not in done.stderr
    assert done.stdout == ""
    assert list(tmp_path.iterdir()) == []
