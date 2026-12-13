"""In-memory TTL cache for Telegram group administrators."""

from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)


class AdminCache:
    """Caches group administrator user IDs per chat_id with a configurable TTL."""

    def __init__(self, ttl_seconds: int = 120) -> None:
        self.ttl_seconds = ttl_seconds
        self._cache: dict[int, tuple[float, frozenset[int]]] = {}

    async def get_admin_ids(self, bot: Bot, chat_id: int) -> frozenset[int]:
        now = time.monotonic()
        entry = self._cache.get(chat_id)
        if entry is not None and now < entry[0]:
            return entry[1]

        try:
            admins = await bot.get_chat_administrators(chat_id)
            admin_ids = frozenset(member.user.id for member in admins)
            self._cache[chat_id] = (now + self.ttl_seconds, admin_ids)
            return admin_ids
        except TelegramAPIError as exc:
            logger.warning("Failed to fetch administrators for chat %s: %s", chat_id, exc)
            # Fall back to stale cache if available
            if entry is not None:
                return entry[1]
            return frozenset()

    async def is_admin(self, bot: Bot, chat_id: int, user_id: int) -> bool:
        admin_ids = await self.get_admin_ids(bot, chat_id)
        return user_id in admin_ids

    def invalidate(self, chat_id: int) -> None:
        self._cache.pop(chat_id, None)
