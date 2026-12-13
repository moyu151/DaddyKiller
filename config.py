"""Configuration loader for DaddyKillerBOT (pure stdlib, no python-dotenv needed)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(env_path: Path) -> None:
    """Parse a simple .env file into os.environ without overriding existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_int_set(raw: str) -> frozenset[int]:
    result: set[int] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        try:
            result.add(int(item))
        except ValueError:
            continue
    return frozenset(result)


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    super_admins: frozenset[int] = field(default_factory=frozenset)
    db_path: Path = Path("data/daddykiller.db")
    notice_delete_seconds: int = 10
    admin_cache_ttl: int = 120
    log_level: str = "INFO"


def load_config(env_file: str | Path = ".env") -> Config:
    """Load runtime configuration from .env (if present) and environment variables."""
    _load_dotenv(Path(env_file))

    bot_token = os.environ.get("BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError(
            "BOT_TOKEN is not set. Configure BOT_TOKEN in .env or environment variables."
        )

    super_admins = _parse_int_set(os.environ.get("SUPER_ADMINS", ""))
    db_path = Path(os.environ.get("DB_PATH", "data/daddykiller.db").strip() or "data/daddykiller.db")
    notice_delete_seconds = max(0, int(os.environ.get("NOTICE_DELETE_SECONDS", "10")))
    admin_cache_ttl = max(10, int(os.environ.get("ADMIN_CACHE_TTL", "120")))
    log_level = os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO"

    return Config(
        bot_token=bot_token,
        super_admins=super_admins,
        db_path=db_path,
        notice_delete_seconds=notice_delete_seconds,
        admin_cache_ttl=admin_cache_ttl,
        log_level=log_level,
    )
