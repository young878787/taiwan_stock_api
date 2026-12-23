from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]

load_dotenv(PROJECT_ROOT / ".env")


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
    app_db_path: Path | None = field(default=None)  # 使用者狀態
    contracts_dir: Path | None = field(default=None)
    # 可觀測性與 API
    log_level: str = field(default="INFO")  # KSTOCK_LOG_LEVEL
    log_levels: str = field(default="")  # KSTOCK_LOG_LEVELS，例 "ingest:DEBUG,api:WARNING"
    alert_webhook: str = field(default="", repr=False)  # KSTOCK_ALERT_WEBHOOK
    api_token: str = field(default="", repr=False)  # KSTOCK_API_TOKEN

    def __post_init__(self) -> None:
        env = os.environ
        if env.get("KSTOCK_DATA_DIR"):
            object.__setattr__(self, "data_dir", Path(env["KSTOCK_DATA_DIR"]))
        object.__setattr__(self, "raw_dir", Path(env.get("KSTOCK_RAW_DIR") or self.data_dir / "raw"))
        object.__setattr__(self, "normalized_dir", Path(env.get("KSTOCK_NORMALIZED_DIR") or self.data_dir / "normalized"))
        if env.get("KSTOCK_LOG_DIR"):
            object.__setattr__(self, "log_dir", Path(env["KSTOCK_LOG_DIR"]))
        for name, default in (
            ("log_dir", self.data_dir / "logs"),
            ("serve_dir", self.data_dir / "serve"),
            ("run_dir", self.data_dir / "run"),
            ("app_db_path", self.data_dir / "app.sqlite3"),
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
        if env.get("KSTOCK_API_TOKEN"):
            object.__setattr__(self, "api_token", env["KSTOCK_API_TOKEN"])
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

    @property
    def finmind_data_url(self) -> str:
        return f"{self.finmind_base_url}/data"


settings = Settings()
