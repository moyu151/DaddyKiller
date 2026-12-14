"""Unit tests for private-chat UI panel builders and callback_data limits."""

import tempfile
import unittest
from pathlib import Path

from admin_cache import AdminCache
from config import Config
from db import Database
from panel import (
    BOTTOM_KEYBOARD,
    _BOOL_LABELS,
    _NUM_META,
    _build_admins_view,
    _build_delete_words_view,
    _build_global_admins_view,
    _build_global_mutes_view,
    _build_global_stats_view,
    _build_global_view,
    _build_groups_view,
    _build_limits_view,
    _build_main_view,
    _build_num_editor_view,
    _build_overview_status_text,
    _build_regexes_view,
    _build_switches_view,
    _build_whitelist_view,
    _build_words_view,
    _can_manage,
    _is_any_listed_admin,
)


class TestPanelViews(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "panel_test.db")
        self.chat_id = -1001987654321
        self.db.upsert_group(self.chat_id, "中文搜索测试群")

    def tearDown(self) -> None:
        self.db.close()
        self._tmpdir.cleanup()

    def _assert_callbacks_valid(self, kb) -> None:
        for row in kb.inline_keyboard:
            for btn in row:
                if btn.callback_data is not None:
                    self.assertLessEqual(
                        len(btn.callback_data.encode("utf-8")),
                        64,
                        f"callback_data exceeds 64 bytes: {btn.callback_data}",
                    )

    def test_all_panel_views_render_with_valid_callbacks(self) -> None:
        self.db.add_keyword(self.chat_id, "这是一个非常长的自定义违禁词测试条目用于验证不会超出长度限制")
        self.db.add_regex(self.chat_id, r"(?:vx|wx)\s*[:：]\s*[a-z0-9_]{5,20}")
        self.db.add_whitelist_user(self.chat_id, 123456789)
        self.db.add_whitelist_username(self.chat_id, "@my_search_bot")
        self.db.add_bot_admin(0, 555666)
        self.db.add_bot_admin(self.chat_id, 777888)
        cfg = Config(bot_token="123:test", super_admins=frozenset({111222}))

        self.db.add_global_mute(999111)

        for text, kb in (
            _build_groups_view([], is_global=True),
            _build_groups_view([(self.chat_id, "中文搜索测试群")], is_global=True),
            _build_main_view(self.db, self.chat_id),
            _build_switches_view(self.db, self.chat_id),
            _build_limits_view(self.db, self.chat_id),
            _build_words_view(self.db, self.chat_id, 0),
            _build_delete_words_view(self.db, self.chat_id, 0),
            _build_regexes_view(self.db, self.chat_id, 0),
            _build_whitelist_view(self.db, self.chat_id, 0),
            _build_admins_view(self.db, self.chat_id, 0),
            _build_global_admins_view(cfg, self.db, 0),
            _build_global_mutes_view(self.db, 0),
            _build_global_stats_view(self.db),
            _build_global_view(cfg, self.db),
            _build_switches_view(self.db, 0),
            _build_limits_view(self.db, 0),
            _build_words_view(self.db, 0, 0),
            _build_regexes_view(self.db, 0, 0),
            _build_whitelist_view(self.db, 0, 0),
        ):
            self.assertTrue(text)
            self._assert_callbacks_valid(kb)

        for key in _NUM_META:
            text, kb = _build_num_editor_view(self.db, self.chat_id, key)
            self.assertTrue(text)
            self._assert_callbacks_valid(kb)

        # Verify all boolean switches + delete-words button + back button are rendered
        _, sw_kb = _build_switches_view(self.db, self.chat_id)
        self.assertEqual(len(sw_kb.inline_keyboard), len(_BOOL_LABELS) + 2)

        # Verify group list shows ✅ / ⏸ status icon
        _, g_kb_on = _build_groups_view(
            [(self.chat_id, "中文搜索测试群")], db=self.db, is_global=True
        )
        self.assertTrue(g_kb_on.inline_keyboard[0][0].text.startswith("✅ "))
        self.db.set_setting(self.chat_id, "enabled", 0)
        _, g_kb_off = _build_groups_view(
            [(self.chat_id, "中文搜索测试群")], db=self.db, is_global=True
        )
        self.assertTrue(g_kb_off.inline_keyboard[0][0].text.startswith("⏸ "))
        self.db.set_setting(self.chat_id, "enabled", 1)

        # Verify persistent bottom keyboard & overview status
        self.assertTrue(BOTTOM_KEYBOARD.is_persistent)
        self.assertEqual(len(BOTTOM_KEYBOARD.keyboard), 2)
        overview = _build_overview_status_text(self.db, [(self.chat_id, "中文搜索测试群")])
        self.assertIn("中文搜索测试群", overview)

    def test_private_access_restricted_to_listed_admins(self) -> None:
        import asyncio

        cfg = Config(bot_token="123:test", super_admins=frozenset({111222}))
        self.db.add_bot_admin(0, 333444)
        self.db.add_bot_admin(self.chat_id, 555666)
        ac = AdminCache()

        # Super admin & global admin & group-listed admin are allowed; stranger is denied
        self.assertTrue(_is_any_listed_admin(cfg, self.db, 111222))
        self.assertTrue(_is_any_listed_admin(cfg, self.db, 333444))
        self.assertTrue(_is_any_listed_admin(cfg, self.db, 555666))
        self.assertFalse(_is_any_listed_admin(cfg, self.db, 999999))

        async def _check():
            ok_group = await _can_manage(None, cfg, self.db, ac, self.chat_id, 555666)
            no_other_group = await _can_manage(None, cfg, self.db, ac, -100999, 555666)
            no_stranger = await _can_manage(None, cfg, self.db, ac, self.chat_id, 999999)
            return ok_group, no_other_group, no_stranger

        ok_group, no_other_group, no_stranger = asyncio.run(_check())
        self.assertTrue(ok_group)
        self.assertFalse(no_other_group)
        self.assertFalse(no_stranger)


if __name__ == "__main__":
    unittest.main()
