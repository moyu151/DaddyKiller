"""Unit tests for the 12-layer detector pipeline (detector.py & rules.py)."""

import unittest

from db import DEFAULT_SETTINGS
from detector import Detector, EntityInfo, MessageInput
from rules import _LEGACY_SEEDED_REGEXES, RAW_BUILTIN_KEYWORDS


class TestDetector(unittest.TestCase):
    def setUp(self) -> None:
        self.detector = Detector()
        self.settings = dict(DEFAULT_SETTINGS)
        self.default_keywords = list(RAW_BUILTIN_KEYWORDS)
        self.default_regexes = list(_LEGACY_SEEDED_REGEXES)

    def _msg(self, text: str = "", user_id: int = 10001, **kwargs) -> MessageInput:
        return MessageInput(chat_id=-1001, user_id=user_id, text=text, **kwargs)

    def _check_with_defaults(self, msg: MessageInput, settings=None, **kwargs):
        s = self.settings if settings is None else settings
        kw = kwargs.pop("custom_keywords", self.default_keywords)
        rx = kwargs.pop("custom_regexes", self.default_regexes)
        return self.detector.check(
            msg, s, custom_keywords=kw, custom_regexes=rx, **kwargs
        )

    # Layer 1: Master switch
    def test_layer1_disabled_allows_everything(self) -> None:
        s = dict(self.settings, enabled=0)
        res = self.detector.check(self._msg("加微信abc12345 https://evil.com"), s)
        self.assertFalse(res.blocked)

    # Layer 2: Channel sender_chat
    def test_layer2_sender_chat(self) -> None:
        res = self.detector.check(self._msg("你好", is_sender_chat=True), self.settings)
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "block_sender_chat")

    # Layer 3: Forwarded message
    def test_layer3_forward(self) -> None:
        res = self.detector.check(self._msg("你好", is_forwarded=True), self.settings)
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "block_forwards")

    # Layer 4: Inline bot card
    def test_layer4_via_bot(self) -> None:
        res = self.detector.check(self._msg("你好", via_bot=True), self.settings)
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "block_via_bot")

    # Layer 5: Media restriction (photo / video / document / sticker / voice)
    def test_layer5_media(self) -> None:
        # By default: photo, video, sticker, voice are OFF (0); document is ON (1)
        self.assertFalse(
            self.detector.check(
                self._msg("", has_media=True, media_type="图片", media_category="photo"),
                self.settings,
            ).blocked
        )
        self.assertFalse(
            self.detector.check(
                self._msg("", has_media=True, media_type="视频", media_category="video"),
                self.settings,
            ).blocked
        )
        self.assertFalse(
            self.detector.check(
                self._msg("", has_media=True, media_type="贴纸", media_category="sticker"),
                self.settings,
            ).blocked
        )
        self.assertFalse(
            self.detector.check(
                self._msg("", has_media=True, media_type="语音", media_category="voice"),
                self.settings,
            ).blocked
        )
        res_doc = self.detector.check(
            self._msg("", has_media=True, media_type="文档", media_category="document"),
            self.settings,
        )
        self.assertTrue(res_doc.blocked)
        self.assertEqual(res_doc.rule, "block_document")

        res_contact = self.detector.check(
            self._msg(
                "出售精仿假钞一手厂家（点头像联系） +1 573 496 6267",
                has_media=True,
                media_type="名片",
                media_category="contact",
            ),
            self.settings,
        )
        self.assertTrue(res_contact.blocked)
        self.assertEqual(res_contact.rule, "block_contact")

        # Even if block_contact=0, contact text containing a keyword is still caught
        res_contact_kw = self._check_with_defaults(
            self._msg(
                "出售精仿假钞一手厂家（点头像联系） +1 573 496 6267",
                has_media=True,
                media_type="名片",
                media_category="contact",
            ),
            dict(self.settings, block_contact=0),
        )
        self.assertTrue(res_contact_kw.blocked)
        self.assertEqual(res_contact_kw.rule, "keyword")

        # When explicitly enabled, each category blocks independently
        s_all = dict(
            self.settings,
            block_photo=1,
            block_video=1,
            block_sticker=1,
            block_voice=1,
        )
        res_photo = self.detector.check(
            self._msg("", has_media=True, media_type="图片", media_category="photo"),
            s_all,
        )
        self.assertTrue(res_photo.blocked)
        self.assertEqual(res_photo.rule, "block_photo")

        res_video = self.detector.check(
            self._msg("", has_media=True, media_type="视频", media_category="video"),
            s_all,
        )
        self.assertTrue(res_video.blocked)
        self.assertEqual(res_video.rule, "block_video")

        res_sticker = self.detector.check(
            self._msg("", has_media=True, media_type="贴纸", media_category="sticker"),
            s_all,
        )
        self.assertTrue(res_sticker.blocked)
        self.assertEqual(res_sticker.rule, "block_sticker")

        res_voice = self.detector.check(
            self._msg("", has_media=True, media_type="语音", media_category="voice"),
            s_all,
        )
        self.assertTrue(res_voice.blocked)
        self.assertEqual(res_voice.rule, "block_voice")

    # Layer 6: Sliding window flood & dry_run isolation
    def test_layer6_flood_and_dry_run(self) -> None:
        s = dict(self.settings, flood_count=3, flood_window=10, repeat_limit=0)
        # dry_run must not mutate flood counter
        for i in range(5):
            res = self.detector.check(
                self._msg("电影", timestamp=100.0 + i), s, dry_run=True
            )
            self.assertFalse(res.blocked)

        # Real checks: 3 allowed, 4th blocked
        for i in range(3):
            res = self.detector.check(self._msg("电影", timestamp=200.0 + i), s)
            self.assertFalse(res.blocked)
        res4 = self.detector.check(self._msg("电影", timestamp=203.0), s)
        self.assertTrue(res4.blocked)
        self.assertEqual(res4.rule, "flood")

        # After window expires, allowed again
        res_later = self.detector.check(self._msg("电影", timestamp=215.0), s)
        self.assertFalse(res_later.blocked)

    def test_layer6b_repeat_limit_and_reset(self) -> None:
        s = dict(self.settings, flood_count=0, repeat_limit=4)
        # First 3 identical messages allowed (even spaced apart)
        for i in range(3):
            res = self.detector.check(
                self._msg("在吗", user_id=30001, timestamp=100.0 + i * 60), s
            )
            self.assertFalse(res.blocked)

        # dry_run must not trigger or mutate repeat counter
        self.assertFalse(
            self.detector.check(self._msg("在吗", user_id=30001), s, dry_run=True).blocked
        )

        # 4th consecutive identical message is blocked (and obeys punishment rules)
        res4 = self.detector.check(
            self._msg("在吗！", user_id=30001, timestamp=300.0), s
        )
        self.assertTrue(res4.blocked)
        self.assertEqual(res4.rule, "repeat")
        self.assertFalse(res4.delete_only)

        # Different message resets counter
        self.assertFalse(
            self.detector.check(self._msg("换个词", user_id=30001, timestamp=360.0), s).blocked
        )
        self.assertFalse(
            self.detector.check(self._msg("在吗", user_id=30001, timestamp=420.0), s).blocked
        )

    # Layer 7: External links, text_link, spaced t.me
    def test_layer7_text_link_entity(self) -> None:
        msg = self._msg(
            "点击查看",
            entities=[EntityInfo(type="text_link", text="点击查看", url="https://spam.example")],
        )
        res = self.detector.check(msg, self.settings)
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "block_links")

    def test_layer7_spaced_tme_link(self) -> None:
        res = self.detector.check(self._msg("进频道 t . m e / mychannel"), self.settings)
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "block_links")

    # Layer 8: Unauthorized @mention + whitelist
    def test_layer8_mentions_and_whitelist(self) -> None:
        res_blocked = self.detector.check(
            self._msg("找 @spam_bot 搜片"),
            self.settings,
            whitelist_usernames={"my_search_bot"},
        )
        self.assertTrue(res_blocked.blocked)
        self.assertEqual(res_blocked.rule, "block_mentions")

        res_ok = self.detector.check(
            self._msg("找 @My_Search_Bot 搜片"),
            self.settings,
            whitelist_usernames={"my_search_bot"},
        )
        self.assertFalse(res_ok.blocked)

    # Layer 9: Max length & max lines
    def test_layer9_max_length_and_lines(self) -> None:
        long_text = "测" * 61
        res_len = self.detector.check(self._msg(long_text), self.settings)
        self.assertTrue(res_len.blocked)
        self.assertEqual(res_len.rule, "max_length")

        multi_line = "第一行\n第二行\n第三行\n第四行"
        res_lines = self.detector.check(self._msg(multi_line), self.settings)
        self.assertTrue(res_lines.blocked)
        self.assertEqual(res_lines.rule, "max_lines")

        # 0 disables the limit
        s = dict(self.settings, max_length=0, max_lines=0)
        self.assertFalse(self.detector.check(self._msg(long_text), s).blocked)
        self.assertFalse(self.detector.check(self._msg(multi_line), s).blocked)

    # Layer 10: Global + group keywords on compact_text
    def test_layer10_builtin_and_custom_keywords(self) -> None:
        # Traditional + emoji obfuscation of seeded "同城约炮"
        res_builtin = self._check_with_defaults(self._msg("同✨城🔥約砲"))
        self.assertTrue(res_builtin.blocked)
        self.assertEqual(res_builtin.rule, "keyword")

        res_custom = self.detector.check(
            self._msg("最新 暴⚡富⚡密⚡码"),
            self.settings,
            custom_keywords=["暴富密码"],
        )
        self.assertTrue(res_custom.blocked)
        self.assertEqual(res_custom.rule, "keyword")

        # Removing a keyword from the list stops blocking it
        self.assertFalse(
            self.detector.check(
                self._msg("同✨城🔥約砲"),
                self.settings,
                custom_keywords=["暴富密码"],
            ).blocked
        )

    # Layer 11: Global/custom regexes, anti-false-positive, phone, wallets
    def test_layer11_contact_and_anti_false_positive(self) -> None:
        # Must NOT false-positive on normal search query without digits
        res_ok = self._check_with_defaults(self._msg("微信 python 机器人"))
        self.assertFalse(res_ok.blocked)

        # Must catch emoji-obfuscated WeChat ad
        res_ad = self._check_with_defaults(self._msg("加➕薇✨信：abc_12345"))
        self.assertTrue(res_ad.blocked)
        self.assertEqual(res_ad.rule, "regex")

    def test_layer11_phone_standard_and_chinese_numerals(self) -> None:
        res_std = self._check_with_defaults(self._msg("电话 138-0013-8000"))
        self.assertTrue(res_std.blocked)
        self.assertEqual(res_std.rule, "regex")

        res_cn = self._check_with_defaults(self._msg("一三八零零一三八零零零"))
        self.assertTrue(res_cn.blocked)
        self.assertEqual(res_cn.rule, "regex")

    def test_layer11_crypto_wallets_case_sensitive(self) -> None:
        # Valid TRC20 address (starts with uppercase T, 34 Base58 chars)
        trc20 = "TNPeeaaFB7K9cmo4uQpcU32zGK8G1NYqeL"
        res_trc = self._check_with_defaults(self._msg(f"打款 {trc20}"))
        self.assertTrue(res_trc.blocked)
        self.assertEqual(res_trc.rule, "regex")

        # Lowercase 't...' is NOT a valid TRC20 address (verifies raw_text matching)
        res_lower = self._check_with_defaults(self._msg(trc20.lower()))
        self.assertFalse(res_lower.blocked)

        # Valid ERC20 address
        erc20 = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"
        res_erc = self._check_with_defaults(self._msg(f"地址 {erc20}"))
        self.assertTrue(res_erc.blocked)
        self.assertEqual(res_erc.rule, "regex")

    def test_layer11_custom_regex_and_invalid_pattern_safety(self) -> None:
        # Invalid regex must not crash; subsequent valid regex still triggers
        res = self.detector.check(
            self._msg("暗号8888"),
            self.settings,
            custom_regexes=["[unclosed_bracket", r"暗号\d{4}"],
        )
        self.assertTrue(res.blocked)
        self.assertEqual(res.rule, "regex")

    # Layer 12: Profile check (keywords only)
    def test_layer12_profile_check(self) -> None:
        res_link = self._check_with_defaults(
            self._msg("搜电影", sender_full_name="张三 t.me/myblog"),
        )
        self.assertFalse(res_link.blocked)

        res_kw = self._check_with_defaults(
            self._msg("搜电影", sender_full_name="专业代开发票"),
        )
        self.assertTrue(res_kw.blocked)
        self.assertEqual(res_kw.rule, "check_profile")
        self.assertTrue(res_kw.delete_only)

        res_custom = self.detector.check(
            self._msg("搜电影", sender_full_name="定制广告昵称"),
            self.settings,
            custom_keywords=["广告昵称"],
        )
        self.assertTrue(res_custom.blocked)
        self.assertEqual(res_custom.rule, "check_profile")

    def test_delete_only_flag_separation(self) -> None:
        # Switch rules -> delete_only=True
        self.assertTrue(
            self._check_with_defaults(self._msg("hi", is_forwarded=True)).delete_only
        )
        self.assertTrue(
            self._check_with_defaults(self._msg("hi", has_media=True)).delete_only
        )
        self.assertTrue(
            self._check_with_defaults(self._msg("t.me/abc")).delete_only
        )
        # Keyword / regex rules -> delete_only=False (follow punishment rules)
        self.assertFalse(
            self._check_with_defaults(self._msg("同城约炮")).delete_only
        )
        self.assertFalse(
            self._check_with_defaults(self._msg("加➕薇✨信：abc_12345")).delete_only
        )

        # Delete-only keyword -> blocked=True, rule="delete_keyword", delete_only=True
        res_dk = self.detector.check(
            self._msg("求资源 仅删测试词"),
            self.settings,
            delete_keywords=["仅删测试词"],
        )
        self.assertTrue(res_dk.blocked)
        self.assertEqual(res_dk.rule, "delete_keyword")
        self.assertTrue(res_dk.delete_only)

    # Normal Chinese search queries should pass cleanly
    def test_normal_search_queries_pass(self) -> None:
        queries = [
            "流浪地球2 4K",
            "微信 python 机器人",
            "三体 电子书 epub",
            "周杰伦 无损音乐",
            "Linux 教程",
        ]
        for idx, q in enumerate(queries):
            res = self.detector.check(
                self._msg(q, user_id=20000 + idx), self.settings
            )
            self.assertFalse(res.blocked, f"Unexpectedly blocked normal query: {q} ({res})")


if __name__ == "__main__":
    unittest.main()
