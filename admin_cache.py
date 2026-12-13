"""In-memory TTL cache for Telegram group administrators (IDs and usernames)."""

from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)


class AdminCache:
    """Caches group administrator user IDs and usernames per chat_id with a TTL."""

    def __init__(self, ttl_seconds: int = 120) -> None:
        self.ttl_seconds = ttl_seconds
        self._cache: dict[int, tuple[float, frozenset[int], frozenset[str]]] = {}

    async def _fetch(
        self, bot: Bot, chat_id: int
    ) -> tuple[frozenset[int], frozenset[str]]:
        now = time.monotonic()
        entry = self._cache.get(chat_id)
        if entry is not None and now < entry[0]:
            return entry[1], entry[2]

        try:
            admins = await bot.get_chat_administrators(chat_id)
            admin_ids = frozenset(member.user.id for member in admins)
            admin_usernames = frozenset(
                member.user.username.lower()
                for member in admins
                if member.user.username
            )
            self._cache[chat_id] = (now + self.ttl_seconds, admin_ids, admin_usernames)
            return admin_ids, admin_usernames
        except TelegramAPIError as exc:
            logger.warning("Failed to fetch administrators for chat %s: %s", chat_id, exc)
            if entry is not None:
                return entry[1], entry[2]
            return frozenset(), frozenset()

    async def get_admin_ids(self, bot: Bot, chat_id: int) -> frozenset[int]:
        admin_ids, _ = await self._fetch(bot, chat_id)
        return admin_ids

    async def get_admin_usernames(self, bot: Bot, chat_id: int) -> frozenset[str]:
        _, admin_usernames = await self._fetch(bot, chat_id)
        return admin_usernames

    async def is_admin(self, bot: Bot, chat_id: int, user_id: int) -> bool:
        admin_ids = await self.get_admin_ids(bot, chat_id)
        return user_id in admin_ids

    def invalidate(self, chat_id: int) -> None:
        self._cache.pop(chat_id, None)
