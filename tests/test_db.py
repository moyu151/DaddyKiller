"""Unit tests for db.py (SQLite WAL storage & settings validation)."""

import tempfile
import unittest
from pathlib import Path

from db import DEFAULT_SETTINGS, Database, validate_setting


class TestDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test.db"
        self.db = Database(self.db_path)

    def tearDown(self) -> None:
        self.db.close()
        self._tmpdir.cleanup()

    def test_wal_mode_enabled(self) -> None:
        mode = self.db._conn.execute("PRAGMA journal_mode;").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")

    def test_default_and_custom_settings(self) -> None:
        chat_id = -100123
        self.assertEqual(self.db.get_settings(chat_id), DEFAULT_SETTINGS)

        self.db.set_setting(chat_id, "max_length", 120)
        self.db.set_setting(chat_id, "action", "delete_perm_mute")
        s = self.db.get_settings(chat_id)
        self.assertEqual(s["max_length"], 120)
        self.assertEqual(s["action"], "delete_perm_mute")

    def test_validate_setting(self) -> None:
        ok, val, _ = validate_setting("enabled", "off")
        self.assertTrue(ok)
        self.assertEqual(val, 0)

        ok, val, _ = validate_setting("action", "delete_mute")
        self.assertTrue(ok)
        self.assertEqual(val, "delete_mute")

        ok, _, _ = validate_setting("action", "kick")
        self.assertFalse(ok)

        ok, _, _ = validate_setting("mute_minutes", "0")
        self.assertFalse(ok)

        ok, _, _ = validate_setting("unknown_key", "1")
        self.assertFalse(ok)

    def test_keywords_and_regexes(self) -> None:
        chat_id = -100456
        self.assertTrue(self.db.add_keyword(chat_id, "测试词"))
        self.assertFalse(self.db.add_keyword(chat_id, "测试词"))
        self.assertEqual(self.db.get_keywords(chat_id), ["测试词"])
        self.assertTrue(self.db.delete_keyword(chat_id, "测试词"))
        self.assertEqual(self.db.get_keywords(chat_id), [])

        self.db.add_keyword(chat_id, "词1")
        self.db.add_keyword(chat_id, "词2")
        self.assertEqual(self.db.clear_keywords(chat_id), 2)
        self.assertEqual(self.db.get_keywords(chat_id), [])

        self.assertTrue(self.db.add_regex(chat_id, r"spam\d+"))
        self.assertEqual(self.db.get_regexes(chat_id), [r"spam\d+"])
        self.assertTrue(self.db.delete_regex(chat_id, r"spam\d+"))
        self.assertEqual(self.db.get_regexes(chat_id), [])

    def test_whitelist_and_strike_reset(self) -> None:
        chat_id = -100789
        user_id = 42
        self.assertEqual(self.db.increment_strike(chat_id, user_id), 1)
        self.assertEqual(self.db.increment_strike(chat_id, user_id), 2)

        # Whitelisting user_id must clear strikes & mute_strikes
        self.assertEqual(self.db.increment_mute_strike(chat_id, user_id), 1)
        self.assertTrue(self.db.add_whitelist_user(chat_id, user_id))
        self.assertEqual(self.db.get_strikes(chat_id, user_id), 0)
        self.assertEqual(self.db.get_mute_strikes(chat_id, user_id), 0)
        self.assertIn(user_id, self.db.get_whitelist_users(chat_id))

        # Username stored lowercase without '@'
        self.assertTrue(self.db.add_whitelist_username(chat_id, "@MySearchBot"))
        self.assertIn("mysearchbot", self.db.get_whitelist_usernames(chat_id))
        self.assertTrue(self.db.remove_whitelist_username(chat_id, "MYSEARCHBOT"))
        self.assertEqual(self.db.get_whitelist_usernames(chat_id), set())

    def test_stats_accumulation(self) -> None:
        chat_id = -100999
        self.db.record_stat(chat_id, deleted=1, muted=1)
        self.db.record_stat(chat_id, deleted=1, banned=1)
        st = self.db.get_stats(chat_id)
        self.assertEqual(st.deleted_count, 2)
        self.assertEqual(st.muted_count, 1)
        self.assertEqual(st.banned_count, 1)

        self.db.upsert_group(chat_id, "统计群A")
        self.db.upsert_group(-100888, "统计群B")
        self.db.record_stat(-100888, deleted=3, muted=2)
        totals, per_group = self.db.get_all_stats()
        self.assertEqual(totals.deleted_count, 5)
        self.assertEqual(totals.muted_count, 3)
        self.assertEqual(totals.banned_count, 1)
        self.assertEqual(per_group[0][0], -100888)

    def test_groups_registry(self) -> None:
        self.db.upsert_group(-100111, "测试搜索群")
        self.assertEqual(self.db.get_group_title(-100111), "测试搜索群")
        self.assertEqual(self.db.get_groups(), [(-100111, "测试搜索群")])

        self.db.upsert_group(-100111, "新群名")
        self.assertEqual(self.db.get_group_title(-100111), "新群名")

        self.db.remove_group(-100111)
        self.assertEqual(self.db.get_groups(), [])

    def test_panel_users_and_meta(self) -> None:
        self.db.add_panel_user(1001)
        self.db.add_panel_user(1001)
        self.db.add_panel_user(1002)
        self.assertEqual(self.db.get_panel_users(), {1001, 1002})

        self.assertEqual(self.db.get_meta("last_commit_sha"), "")
        self.db.set_meta("last_commit_sha", "abc1234")
        self.assertEqual(self.db.get_meta("last_commit_sha"), "abc1234")

    def test_bot_admins_global_and_group(self) -> None:
        self.assertTrue(self.db.add_bot_admin(0, 9001))
        self.assertTrue(self.db.add_bot_admin(-100555, 9002))
        self.assertEqual(self.db.get_bot_admins(0), {9001})
        self.assertEqual(self.db.get_bot_admins(-100555), {9002})
        self.assertEqual(self.db.get_all_bot_admin_user_ids(), {9001, 9002})

        self.assertTrue(self.db.remove_bot_admin(-100555, 9002))
        self.assertEqual(self.db.get_bot_admins(-100555), set())

    def test_global_settings_inheritance_and_toggle(self) -> None:
        g1 = -100101
        g2 = -100102
        self.db.upsert_group(g1, "群1")
        self.db.upsert_group(g2, "群2")

        # Global settings & rules (chat_id=0)
        self.db.set_setting(0, "max_length", 80)
        self.db.set_setting(g2, "max_length", 120)
        self.db.add_keyword(0, "全局词")
        self.db.add_keyword(g1, "群1词")
        self.db.add_regex(0, r"global\d+")
        self.db.add_whitelist_username(0, "@global_bot")
        self.db.add_whitelist_user(0, 8888)

        # When global_enabled=True: g1 inherits 80, g2 keeps its override 120
        self.assertTrue(self.db.is_global_enabled())
        self.assertEqual(self.db.get_settings(g1)["max_length"], 80)
        self.assertEqual(self.db.get_settings(g2)["max_length"], 120)
        eff_kw = self.db.get_effective_keywords(g1)
        self.assertIn("全局词", eff_kw)
        self.assertIn("群1词", eff_kw)
        self.assertIn(r"global\d+", self.db.get_effective_regexes(g1))
        self.assertIn("global_bot", self.db.get_effective_whitelist_usernames(g1))
        self.assertIn(8888, self.db.get_effective_whitelist_users(g1))

        # When global_enabled=False: groups ignore global settings/rules, keep own enabled=1
        self.db.set_global_enabled(False)
        self.assertEqual(self.db.get_settings(g1)["enabled"], 1)
        self.assertEqual(self.db.get_settings(g1)["max_length"], 60)
        self.assertEqual(self.db.get_effective_keywords(g1), ["群1词"])
        self.assertEqual(self.db.get_effective_regexes(g1), [])
        self.assertEqual(self.db.get_effective_whitelist_users(g1), set())

        # Global keywords are pre-seeded; only manually added global regex exists
        self.assertGreater(len(self.db.get_keywords(0)), 50)
        self.assertEqual(self.db.get_regexes(0), [r"global\d+"])

        # Re-enable and sync global settings to all groups (clears g2's 120 override)
        self.db.set_global_enabled(True)
        synced = self.db.sync_global_settings_to_all_groups()
        self.assertEqual(synced, 2)
        self.assertEqual(self.db.get_settings(g2)["max_length"], 80)

    def test_global_muted_users(self) -> None:
        self.assertTrue(self.db.add_global_mute(777001))
        self.assertFalse(self.db.add_global_mute(777001))
        self.assertTrue(self.db.is_global_muted(777001))
        self.assertEqual(self.db.get_global_muted_users(), [777001])

        self.assertTrue(self.db.remove_global_mute(777001))
        self.assertFalse(self.db.is_global_muted(777001))
        self.assertEqual(self.db.get_global_muted_users(), [])

    def test_delete_keywords_and_deduplication_with_forbidden_keywords(self) -> None:
        g1 = -100301
        self.db.add_keyword(0, "全局违禁")
        self.db.add_keyword(g1, "本群违禁")

        # Cannot add delete_keyword if it already exists in global or group forbidden keywords
        self.assertFalse(self.db.add_delete_keyword(g1, "全局违禁"))
        self.assertFalse(self.db.add_delete_keyword(g1, "本群违禁"))
        self.assertFalse(self.db.add_delete_keyword(0, "全局违禁"))

        # Normal delete_keyword succeeds
        self.assertTrue(self.db.add_delete_keyword(0, "全局仅删"))
        self.assertTrue(self.db.add_delete_keyword(g1, "本群仅删"))
        self.assertEqual(
            self.db.get_effective_delete_keywords(g1),
            ["全局仅删", "本群仅删"],
        )

        # Adding a word to forbidden keywords removes it from delete_keywords
        self.db.add_keyword(0, "全局仅删")
        self.db.add_keyword(g1, "本群仅删")
        self.assertEqual(self.db.get_delete_keywords(0), [])
        self.assertEqual(self.db.get_delete_keywords(g1), [])
        self.assertEqual(self.db.get_effective_delete_keywords(g1), [])


if __name__ == "__main__":
    unittest.main()
