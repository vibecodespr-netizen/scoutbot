"""Central configuration loaded from environment variables (.env supported)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from core.exceptions import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")

VALID_FREQUENCIES = {"every_run", "daily", "weekly"}

# Nairobi schedule expressed in UTC (Africa/Nairobi is UTC+3 year-round).
SCHEDULE_UTC = (5, 11, 17)  # 08:00, 14:00, 20:00 Nairobi


def _env_str(key: str, default: str) -> str:
    value = os.getenv(key, "").strip()
    return value or default


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{key} must be an integer, got {raw!r}") from exc


@dataclass
class Settings:
    timezone: str = field(default_factory=lambda: _env_str("TIMEZONE", "Africa/Nairobi"))
    database_path: Path = field(
        default_factory=lambda: PROJECT_ROOT / _env_str("DATABASE_PATH", "data/scoutbot.db")
    )
    log_level: str = field(default_factory=lambda: _env_str("LOG_LEVEL", "INFO").upper())
    report_directory: Path = field(
        default_factory=lambda: PROJECT_ROOT / _env_str("REPORT_DIRECTORY", "reports")
    )
    request_timeout: int = field(default_factory=lambda: _env_int("REQUEST_TIMEOUT", 30))
    max_retries: int = field(default_factory=lambda: _env_int("MAX_RETRIES", 3))
    collector_concurrency: int = field(
        default_factory=lambda: _env_int("COLLECTOR_CONCURRENCY", 5)
    )
    github_token: str = field(default_factory=lambda: os.getenv("GITHUB_TOKEN", "").strip())
    telegram_bot_token: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    )
    telegram_chat_id: str = field(
        default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip()
    )
    discord_webhook_url: str = field(
        default_factory=lambda: os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    )

    @property
    def backup_directory(self) -> Path:
        return self.database_path.parent / "backups"

    def ensure_directories(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_directory.mkdir(parents=True, exist_ok=True)
        (self.report_directory / "archive").mkdir(parents=True, exist_ok=True)
        self.backup_directory.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    return Settings()
