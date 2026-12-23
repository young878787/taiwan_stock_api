"""金鑰遮罩（D12）：URL query、Authorization header、webhook URL、例外訊息與 extra 都不得外洩。"""

from __future__ import annotations

import io
import time
from datetime import datetime

import httpx
import pytest

from kstock.config.settings import Settings
from kstock.obs import TAIPEI, get_logger, log_event, setup_logging, shutdown_logging
from kstock.obs.formatter import Masker

WEBHOOK = "https://ntfy.example.test/my-private-topic-991"
TOKEN = "fm-settings-token-0001"


@pytest.fixture
def capture(tmp_path, monkeypatch):
    for name in ("KSTOCK_LOG_DIR", "KSTOCK_LOG_LEVEL", "KSTOCK_LOG_LEVELS", "KSTOCK_ALERT_WEBHOOK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)
    settings = Settings(
        data_dir=tmp_path / "data",
        finmind_token=TOKEN,
        shioaji_key="sj-key-7777",
        shioaji_secret="sj-secret-8888",
        alert_webhook=WEBHOOK,
        api_token="api-bearer-5555",
        fugle_api_key="fugle-key-3333",
    )
    stream = io.StringIO()
    setup_logging(settings, clock=lambda: datetime(2026, 12, 22, 9, 0, tzinfo=TAIPEI), stream=stream)

    def read() -> str:
        files = sorted(settings.log_dir.rglob("*.jsonl"))
        return "\n".join(f.read_text(encoding="utf-8") for f in files) + stream.getvalue()

    yield read
    shutdown_logging()


@pytest.mark.parametrize(
    ("message", "secret"),
    [
        ("GET https://api.finmindtrade.com/api/v4/data?dataset=x&token=unknownTok123", "unknownTok123"),
        ("https://x.test/a?api_key=K-123456&b=1", "K-123456"),
        ("Authorization: Bearer eyJhbGciOi.payload.sig", "eyJhbGciOi.payload.sig"),
        ("headers={'Authorization': 'Basic dXNlcjpwYXNz'}", "dXNlcjpwYXNz"),
        ('{"authorization": "raw-credential-42"}', "raw-credential-42"),
        ("sent Bearer abc123def456", "abc123def456"),
        ("raw=[(b'authorization', b'Basic dXNlcjp0dXBsZQ==')]", "dXNlcjp0dXBsZQ=="),
        ('{"token": "json-token-42", "a": 1}', "json-token-42"),
        ("secret_key=zzz-999", "zzz-999"),
        ("POST https://discord.com/api/webhooks/1234567/AbCdEf-ghi failed", "AbCdEf-ghi"),
        ("POST https://api.telegram.org/bot123456:AAH-xyz/sendMessage", "AAH-xyz"),
        ("proxy http://user:hunter2pw@proxy.test:8080", "hunter2pw"),
        (f"literal {TOKEN} in text", TOKEN),
        (f"webhook {WEBHOOK} failed", "my-private-topic-991"),
        ("X-API-KEY fugle-key-3333", "fugle-key-3333"),
        ("shioaji sj-key-7777 / sj-secret-8888 / api-bearer-5555", "sj-secret-8888"),
    ],
)
def test_message_is_masked_in_file_and_console(capture, message, secret):
    get_logger("ingest").warning(message)
    out = capture()
    assert secret not in out
    assert "***" in out


def test_masked_text_keeps_the_rest(capture):
    log_event(get_logger("ingest"), "INFO", "x", "GET https://x.test/d?dataset=abc&token=zzz123&data_id=2330")
    assert "dataset=abc&token=***&data_id=2330" in capture()


def test_exception_message_with_token_url_is_masked(capture):
    transport = httpx.MockTransport(lambda request: httpx.Response(402, request=request))
    with httpx.Client(transport=transport, timeout=5) as client:
        try:
            client.get("https://api.finmindtrade.com/api/v4/data", params={"token": "live-token-abc"}).raise_for_status()
        except httpx.HTTPStatusError:
            get_logger("ingest").exception("finmind 失敗")
    out = capture()
    assert "live-token-abc" not in out and "token=***" in out
    assert '"error_type": "rate_limited"' in out


def test_extra_is_masked_by_key_and_recursively(capture):
    log_event(
        get_logger("api"),
        "WARNING",
        "request",
        symbol="2330",
        headers={"Authorization": "Token plain-9", "x-api-key": "plain-8", "Cookie": "sid=plain-7"},
        finmind_token="plain-6",
        nested=[{"shioaji_secret": "plain-5"}, f"see {TOKEN}"],
        prompt_tokens=10,
    )
    out = capture()
    for secret in ("plain-9", "plain-8", "plain-7", "plain-6", "plain-5", TOKEN):
        assert secret not in out
    assert '"prompt_tokens": 10' in out and '"symbol": "2330"' in out


def test_header_pairs_are_masked(capture):
    pairs = [(b"Authorization", b"Basic cGFpcjpwYWly"), ("x-api-key", "pair-key-1"), ("accept", "json")]
    log_event(get_logger("api"), "WARNING", "request", raw_headers=pairs)
    out = capture()
    assert "cGFpcjpwYWly" not in out and "pair-key-1" not in out
    assert '["accept", "json"]' in out


def test_masker_ignores_short_or_empty_secrets():
    masker = Masker(["", "ab"])
    assert masker.text("abc about key") == "abc about key"


@pytest.mark.parametrize("unit", ["a", "a_", "a.", "://a", "x-token-"])
def test_masking_long_strings_is_linear(unit):
    # 上游回應片段可能整段進 extra；遮罩樣式不得退化成平方級
    text = unit * (100_000 // len(unit))
    started = time.perf_counter()
    Masker().text(text)
    assert time.perf_counter() - started < 1.0
