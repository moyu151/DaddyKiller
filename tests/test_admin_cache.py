"""Unit tests for admin_cache.py."""

import asyncio
import unittest
from types import SimpleNamespace

from admin_cache import AdminCache


class _FakeBot:
    def __init__(self, members):
        self._members = members
        self.calls = 0

    async def get_chat_administrators(self, chat_id: int):
        self.calls += 1
        return self._members


class TestAdminCache(unittest.TestCase):
    def test_caches_admin_ids_and_lowercase_usernames(self) -> None:
        members = [
            SimpleNamespace(user=SimpleNamespace(id=101, username="GroupOwner")),
            SimpleNamespace(user=SimpleNamespace(id=102, username="SearchBot")),
            SimpleNamespace(user=SimpleNamespace(id=103, username=None)),
        ]
        bot = _FakeBot(members)
        cache = AdminCache(ttl_seconds=120)

        async def _run():
            ids = await cache.get_admin_ids(bot, -1001)
            names = await cache.get_admin_usernames(bot, -1001)
            is_adm = await cache.is_admin(bot, -1001, 102)
            return ids, names, is_adm

        ids, names, is_adm = asyncio.run(_run())
        self.assertEqual(ids, frozenset({101, 102, 103}))
        self.assertEqual(names, frozenset({"groupowner", "searchbot"}))
        self.assertTrue(is_adm)
        # Single Telegram API call reused across all 3 lookups
        self.assertEqual(bot.calls, 1)


if __name__ == "__main__":
    unittest.main()
