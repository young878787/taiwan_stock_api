
import pytest

from kstock.config.settings import PROJECT_ROOT, Settings


def test_default_resolved_from_project_root():
    s = Settings()
    assert s.data_dir == PROJECT_ROOT / "data"
    assert s.normalized_dir == s.data_dir / "normalized"
    assert s.raw_dir == s.data_dir / "raw"


def test_env_overrides_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("KSTOCK_DATA_DIR", str(tmp_path / "custom"))
    s = Settings()
    assert s.data_dir == tmp_path / "custom"
    assert s.normalized_dir == tmp_path / "custom" / "normalized"


def test_constructor_values_honored_without_env(monkeypatch, tmp_path):
    monkeypatch.delenv("FINMIND_VOLUME_UNIT", raising=False)
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)
    monkeypatch.delenv("KSTOCK_DATA_DIR", raising=False)
    s = Settings(data_dir=tmp_path / "x", finmind_token="abc", finmind_volume_unit="shares")
    assert s.data_dir == tmp_path / "x"
    assert s.finmind_token == "abc"
    assert s.finmind_volume_unit == "shares"


def test_finmind_data_url(tmp_path):
    s = Settings(finmind_base_url="https://api.finmindtrade.com/api/v4")
    assert s.finmind_data_url == "https://api.finmindtrade.com/api/v4/data"


def test_keys_placeholder_allowed_empty():
    s = Settings()
    assert isinstance(s.shioaji_key, str)
    assert isinstance(s.finmind_token, str)

# ── 服務層路徑與可觀測性設定（WP-J） ──────────────────────────────
_SERVICE_ENV = (
    "KSTOCK_DATA_DIR",
    "KSTOCK_LOG_DIR",
    "KSTOCK_LOG_LEVEL",
    "KSTOCK_LOG_LEVELS",
    "KSTOCK_ALERT_WEBHOOK",
    "KSTOCK_ALLOWED_HOSTS",
    "KSTOCK_TLS_CERT",
    "KSTOCK_TLS_KEY",
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in _SERVICE_ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_service_paths_follow_data_dir(clean_env, tmp_path):
    s = Settings(data_dir=tmp_path / "d")
    assert s.log_dir == tmp_path / "d" / "logs"
    assert s.serve_dir == tmp_path / "d" / "serve"
    assert s.run_dir == tmp_path / "d" / "run"
    assert s.contracts_dir == PROJECT_ROOT / "contracts"
    assert (s.log_level, s.log_levels, s.alert_webhook) == ("INFO", "", "")
    assert (s.allowed_hosts, s.tls_cert, s.tls_key) == ((), None, None)


def test_service_paths_follow_env_data_dir(clean_env, tmp_path):
    clean_env.setenv("KSTOCK_DATA_DIR", str(tmp_path / "e"))
    s = Settings()
    assert s.log_dir == tmp_path / "e" / "logs"
    assert s.run_dir == tmp_path / "e" / "run"


def test_contracts_dir_follows_project_root(clean_env, tmp_path):
    assert Settings(project_root=tmp_path).contracts_dir == tmp_path / "contracts"


def test_service_env_overrides(clean_env, tmp_path):
    clean_env.setenv("KSTOCK_LOG_DIR", str(tmp_path / "mylogs"))
    clean_env.setenv("KSTOCK_LOG_LEVEL", "DEBUG")
    clean_env.setenv("KSTOCK_LOG_LEVELS", "ingest:DEBUG,api:WARNING")
    clean_env.setenv("KSTOCK_ALERT_WEBHOOK", "https://hooks.example.test/abc")
    clean_env.setenv("KSTOCK_ALLOWED_HOSTS", "kstock.home, 192.168.1.5,")
    clean_env.setenv("KSTOCK_TLS_CERT", str(tmp_path / "cert.pem"))
    clean_env.setenv("KSTOCK_TLS_KEY", str(tmp_path / "key.pem"))
    s = Settings(data_dir=tmp_path / "d")
    assert s.log_dir == tmp_path / "mylogs"
    assert s.log_level == "DEBUG"
    assert s.log_levels == "ingest:DEBUG,api:WARNING"
    assert s.alert_webhook == "https://hooks.example.test/abc"
    assert s.allowed_hosts == ("kstock.home", "192.168.1.5")
    assert (s.tls_cert, s.tls_key) == (tmp_path / "cert.pem", tmp_path / "key.pem")


def test_explicit_service_paths_kept_without_env(clean_env, tmp_path):
    s = Settings(data_dir=tmp_path / "d", log_dir=tmp_path / "l", run_dir=tmp_path / "r")
    assert s.log_dir == tmp_path / "l"
    assert s.run_dir == tmp_path / "r"
    assert s.serve_dir == tmp_path / "d" / "serve"


def test_webhook_not_in_repr(clean_env):
    s = Settings(alert_webhook="https://hooks.example.test/s3cret")
    assert "s3cret" not in repr(s)


# ── 盤中即時行情 ──────────────────────────────
_LIVE_ENV = ("SOURCE", "INTERVAL_S", "MAX_INTERVAL_S", "DAILY_REQUESTS", "MAX_SYMBOLS")


@pytest.fixture
def live_env(clean_env):
    for name in _LIVE_ENV:
        clean_env.delenv(f"KSTOCK_LIVE_{name}", raising=False)
    clean_env.delenv("FUGLE_API_KEY", raising=False)
    return clean_env


def test_live_is_off_by_default(live_env):
    s = Settings()
    assert (s.live_source, s.live_interval_s, s.live_daily_requests, s.live_max_symbols) == ("off", 15.0, 4000, 100)
    assert s.fugle_api_key == ""


def test_live_env_overrides_and_hides_the_key(live_env):
    live_env.setenv("KSTOCK_LIVE_SOURCE", "mis")
    live_env.setenv("KSTOCK_LIVE_INTERVAL_S", "5")
    live_env.setenv("FUGLE_API_KEY", "fugle-secret-value")
    s = Settings()
    assert (s.live_source, s.live_interval_s) == ("mis", 5.0)
    assert "fugle-secret-value" not in repr(s)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SOURCE", "yahoo"),
        ("INTERVAL_S", "3"),  # 短於來源宣告的 5 秒
        ("INTERVAL_S", "90"),  # 大於放慢上限
        ("DAILY_REQUESTS", "4001"),
        ("MAX_SYMBOLS", "101"),
        ("MAX_SYMBOLS", "0"),
    ],
)
def test_live_limits_cannot_be_raised(live_env, name, value):
    live_env.setenv(f"KSTOCK_LIVE_{name}", value)
    with pytest.raises(ValueError, match=f"KSTOCK_LIVE_{name}"):
        Settings()
