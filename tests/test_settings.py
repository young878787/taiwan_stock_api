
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
    "KSTOCK_API_TOKEN",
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
    assert s.app_db_path == tmp_path / "d" / "app.sqlite3"
    assert s.contracts_dir == PROJECT_ROOT / "contracts"
    assert (s.log_level, s.log_levels, s.alert_webhook, s.api_token) == ("INFO", "", "", "")


def test_service_paths_follow_env_data_dir(clean_env, tmp_path):
    clean_env.setenv("KSTOCK_DATA_DIR", str(tmp_path / "e"))
    s = Settings()
    assert s.log_dir == tmp_path / "e" / "logs"
    assert s.run_dir == tmp_path / "e" / "run"
    assert s.app_db_path == tmp_path / "e" / "app.sqlite3"


def test_contracts_dir_follows_project_root(clean_env, tmp_path):
    assert Settings(project_root=tmp_path).contracts_dir == tmp_path / "contracts"


def test_service_env_overrides(clean_env, tmp_path):
    clean_env.setenv("KSTOCK_LOG_DIR", str(tmp_path / "mylogs"))
    clean_env.setenv("KSTOCK_LOG_LEVEL", "DEBUG")
    clean_env.setenv("KSTOCK_LOG_LEVELS", "ingest:DEBUG,api:WARNING")
    clean_env.setenv("KSTOCK_ALERT_WEBHOOK", "https://hooks.example.test/abc")
    clean_env.setenv("KSTOCK_API_TOKEN", "t0ken-value")
    s = Settings(data_dir=tmp_path / "d")
    assert s.log_dir == tmp_path / "mylogs"
    assert s.log_level == "DEBUG"
    assert s.log_levels == "ingest:DEBUG,api:WARNING"
    assert s.alert_webhook == "https://hooks.example.test/abc"
    assert s.api_token == "t0ken-value"


def test_explicit_service_paths_kept_without_env(clean_env, tmp_path):
    s = Settings(data_dir=tmp_path / "d", log_dir=tmp_path / "l", run_dir=tmp_path / "r")
    assert s.log_dir == tmp_path / "l"
    assert s.run_dir == tmp_path / "r"
    assert s.serve_dir == tmp_path / "d" / "serve"


def test_new_secrets_not_in_repr(clean_env):
    s = Settings(alert_webhook="https://hooks.example.test/s3cret", api_token="s3cret-token")
    assert "s3cret" not in repr(s)
