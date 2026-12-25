from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]

load_dotenv(PROJECT_ROOT / ".env")

# 盤中輪詢的硬上限（計畫 2026-12-23 使用者定案）：間隔不短於來源宣告的 userDelay 5 秒
MIN_LIVE_INTERVAL_S = 5.0
MAX_LIVE_REQUESTS = 4000
MAX_LIVE_SYMBOLS = 100


@dataclass(frozen=True)
class Settings:
    project_root: Path = field(default=PROJECT_ROOT)
    data_dir: Path = field(default=PROJECT_ROOT / "data")
    raw_dir: Path = field(default=PROJECT_ROOT / "data" / "raw")
    normalized_dir: Path = field(default=PROJECT_ROOT / "data" / "normalized")
    finmind_token: str = field(default="")
    finmind_base_url: str = field(default="https://api.finmindtrade.com/api/v4")
    finmind_volume_unit: str = field(default="shares")
    twse_base_url: str = field(default="https://www.twse.com.tw")
    shioaji_key: str = field(default="")
    shioaji_secret: str = field(default="")
    # AI 金鑰（qlab 子專案：Qlib + RD-Agent；與 kstock 共用同一份 .env）
    openai_api_key: str = field(default="")
    deepseek_api_key: str = field(default="")
    deepseek_base_url: str = field(default="https://api.deepseek.com/v1")
    openrouter_api_key: str = field(default="")
    openrouter_base_url: str = field(default="https://openrouter.ai/api/v1")
    openrouter_model: str = field(default="deepseek/deepseek-chat-v3-0324")
    # 服務層路徑：未指定時跟著 data_dir（contracts_dir 跟著 project_root），初始化後一定是 Path
    log_dir: Path | None = field(default=None)  # KSTOCK_LOG_DIR
    serve_dir: Path | None = field(default=None)  # 衍生服務層，可刪掉重建
    run_dir: Path | None = field(default=None)  # ops.sqlite3、collector.lock
    contracts_dir: Path | None = field(default=None)
    # PostgreSQL（狀態與行情正本；kstock.db）
    db_host: str = field(default="127.0.0.1")  # KSTOCK_DB_HOST；以 / 開頭時為 Unix socket 目錄
    db_port: int = field(default=5432)  # KSTOCK_DB_PORT
    db_name: str = field(default="kstock")  # KSTOCK_DB_NAME
    db_user: str = field(default="kstock")  # KSTOCK_DB_USER
    db_password: str = field(default="", repr=False)  # KSTOCK_DB_PASSWORD
    backup_dir: Path | None = field(default=None)  # KSTOCK_BACKUP_DIR；預設 <data_dir>/backups/postgres
    # 可觀測性與 API
    log_level: str = field(default="INFO")  # KSTOCK_LOG_LEVEL
    log_levels: str = field(default="")  # KSTOCK_LOG_LEVELS，例 "ingest:DEBUG,api:WARNING"
    alert_webhook: str = field(default="", repr=False)  # KSTOCK_ALERT_WEBHOOK
    allowed_hosts: tuple[str, ...] = field(default=())  # KSTOCK_ALLOWED_HOSTS：本機以外可用的主機名稱，逗號分隔
    tls_cert: Path | None = field(default=None)  # KSTOCK_TLS_CERT；綁非本機位址時必填
    tls_key: Path | None = field(default=None)  # KSTOCK_TLS_KEY
    # 盤中即時行情（kstock.live；預設關閉）
    live_source: str = field(default="off")  # KSTOCK_LIVE_SOURCE：off／mis
    live_interval_s: float = field(default=15.0)  # KSTOCK_LIVE_INTERVAL_S
    live_max_interval_s: float = field(default=60.0)  # KSTOCK_LIVE_MAX_INTERVAL_S
    live_daily_requests: int = field(default=4000)  # KSTOCK_LIVE_DAILY_REQUESTS
    live_max_symbols: int = field(default=100)  # KSTOCK_LIVE_MAX_SYMBOLS
    mis_base_url: str = field(default="https://mis.twse.com.tw")  # MIS_BASE_URL
    fugle_api_key: str = field(default="", repr=False)  # FUGLE_API_KEY

    def __post_init__(self) -> None:
        env = os.environ
        if env.get("KSTOCK_DATA_DIR"):
            object.__setattr__(self, "data_dir", Path(env["KSTOCK_DATA_DIR"]))
        object.__setattr__(self, "raw_dir", Path(env.get("KSTOCK_RAW_DIR") or self.data_dir / "raw"))
        object.__setattr__(self, "normalized_dir", Path(env.get("KSTOCK_NORMALIZED_DIR") or self.data_dir / "normalized"))
        if env.get("KSTOCK_LOG_DIR"):
            object.__setattr__(self, "log_dir", Path(env["KSTOCK_LOG_DIR"]))
        if env.get("KSTOCK_BACKUP_DIR"):
            object.__setattr__(self, "backup_dir", Path(env["KSTOCK_BACKUP_DIR"]))
        for name, default in (
            ("log_dir", self.data_dir / "logs"),
            ("serve_dir", self.data_dir / "serve"),
            ("run_dir", self.data_dir / "run"),
            ("backup_dir", self.data_dir / "backups" / "postgres"),
            ("contracts_dir", self.project_root / "contracts"),
        ):
            if getattr(self, name) is None:
                object.__setattr__(self, name, default)
        if env.get("KSTOCK_LOG_LEVEL"):
            object.__setattr__(self, "log_level", env["KSTOCK_LOG_LEVEL"])
        if env.get("KSTOCK_LOG_LEVELS"):
            object.__setattr__(self, "log_levels", env["KSTOCK_LOG_LEVELS"])
        if env.get("KSTOCK_ALERT_WEBHOOK"):
            object.__setattr__(self, "alert_webhook", env["KSTOCK_ALERT_WEBHOOK"])
        if env.get("KSTOCK_ALLOWED_HOSTS"):
            names = [name.strip() for name in env["KSTOCK_ALLOWED_HOSTS"].split(",")]
            object.__setattr__(self, "allowed_hosts", tuple(name for name in names if name))
        for name in ("tls_cert", "tls_key"):
            if env.get(f"KSTOCK_{name.upper()}"):
                object.__setattr__(self, name, Path(env[f"KSTOCK_{name.upper()}"]))
        for name, cast in (("host", str), ("port", int), ("name", str), ("user", str), ("password", str)):
            if value := env.get(f"KSTOCK_DB_{name.upper()}"):
                object.__setattr__(self, f"db_{name}", cast(value))
        if env.get("FINMIND_TOKEN"):
            object.__setattr__(self, "finmind_token", env["FINMIND_TOKEN"])
        if env.get("FINMIND_BASE_URL"):
            object.__setattr__(self, "finmind_base_url", env["FINMIND_BASE_URL"])
        if env.get("FINMIND_VOLUME_UNIT"):
            object.__setattr__(self, "finmind_volume_unit", env["FINMIND_VOLUME_UNIT"])
        if env.get("TWSE_BASE_URL"):
            object.__setattr__(self, "twse_base_url", env["TWSE_BASE_URL"])
        if env.get("SHIOAJI_KEY"):
            object.__setattr__(self, "shioaji_key", env["SHIOAJI_KEY"])
        if env.get("SHIOAJI_SECRET"):
            object.__setattr__(self, "shioaji_secret", env["SHIOAJI_SECRET"])
        if env.get("OPENAI_API_KEY"):
            object.__setattr__(self, "openai_api_key", env["OPENAI_API_KEY"])
        if env.get("DEEPSEEK_API_KEY"):
            object.__setattr__(self, "deepseek_api_key", env["DEEPSEEK_API_KEY"])
        if env.get("DEEPSEEK_BASE_URL"):
            object.__setattr__(self, "deepseek_base_url", env["DEEPSEEK_BASE_URL"])
        if env.get("OPENROUTER_API_KEY"):
            object.__setattr__(self, "openrouter_api_key", env["OPENROUTER_API_KEY"])
        if env.get("OPENROUTER_BASE_URL"):
            object.__setattr__(self, "openrouter_base_url", env["OPENROUTER_BASE_URL"])
        if env.get("OPENROUTER_MODEL"):
            object.__setattr__(self, "openrouter_model", env["OPENROUTER_MODEL"])

        self._load_live(env)

    def _load_live(self, env: Mapping[str, str]) -> None:
        """盤中行情設定；數值不合理時在啟動當下就失敗，不等到開盤。"""
        casts = {
            "live_source": ("KSTOCK_LIVE_SOURCE", str),
            "live_interval_s": ("KSTOCK_LIVE_INTERVAL_S", float),
            "live_max_interval_s": ("KSTOCK_LIVE_MAX_INTERVAL_S", float),
            "live_daily_requests": ("KSTOCK_LIVE_DAILY_REQUESTS", int),
            "live_max_symbols": ("KSTOCK_LIVE_MAX_SYMBOLS", int),
            "mis_base_url": ("MIS_BASE_URL", str),
            "fugle_api_key": ("FUGLE_API_KEY", str),
        }
        for name, (key, cast) in casts.items():
            if env.get(key):
                object.__setattr__(self, name, cast(env[key]))
        if self.live_source not in ("off", "mis"):
            raise ValueError(f"KSTOCK_LIVE_SOURCE 只能是 off 或 mis：{self.live_source!r}")
        if not MIN_LIVE_INTERVAL_S <= self.live_interval_s <= self.live_max_interval_s:
            raise ValueError(f"KSTOCK_LIVE_INTERVAL_S 不得小於 {MIN_LIVE_INTERVAL_S:g} 秒，也不得大於 KSTOCK_LIVE_MAX_INTERVAL_S")
        if not 1 <= self.live_max_symbols <= MAX_LIVE_SYMBOLS:
            raise ValueError(f"KSTOCK_LIVE_MAX_SYMBOLS 須為 1～{MAX_LIVE_SYMBOLS}")
        if not 1 <= self.live_daily_requests <= MAX_LIVE_REQUESTS:
            raise ValueError(f"KSTOCK_LIVE_DAILY_REQUESTS 須為 1～{MAX_LIVE_REQUESTS}")

    @property
    def finmind_data_url(self) -> str:
        return f"{self.finmind_base_url}/data"


settings = Settings()
