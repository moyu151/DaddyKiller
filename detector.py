"""12-layer pure-rule spam/ad detection pipeline decoupled from aiogram."""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from cleaner import compact_text, normalize_digits_text, normalize_text
from rules import (
    BUILTIN_KEYWORDS,
    CONTACT_COMPACT_RE,
    CONTACT_NORMALIZED_RE,
    ERC20_WALLET_RE,
    EXTERNAL_DOMAIN_RE,
    MENTION_RE,
    PHONE_DIGITS_RE,
    PHONE_NORMALIZED_RE,
    PROFILE_LINK_RE,
    SPACED_TG_LINK_RE,
    TRC20_WALLET_RE,
)

_INVISIBLE_STRIP_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufeff\uffa0]"
)


@dataclass(frozen=True, slots=True)
class EntityInfo:
    """Minimal Telegram entity representation decoupled from aiogram."""

    type: str
    text: str = ""
    url: str = ""


@dataclass(slots=True)
class MessageInput:
    """Pure message payload for the 12-layer detector (easy to unit test)."""

    chat_id: int
    user_id: int
    text: str = ""
    entities: list[EntityInfo] = field(default_factory=list)
    has_media: bool = False
    media_type: str = ""
    media_category: str = ""  # "photo" | "video" | "document" | "sticker" | "voice"
    is_forwarded: bool = False
    via_bot: bool = False
    is_sender_chat: bool = False
    sender_full_name: str = ""
    sender_username: str = ""
    timestamp: float | None = None


@dataclass(frozen=True, slots=True)
class DetectionResult:
    """Result returned by Detector.check()."""

    blocked: bool
    rule: str = ""
    reason: str = ""
    detail: str = ""
    delete_only: bool = False


class FloodTracker:
    """In-memory sliding window flood detector keyed by (chat_id, user_id)."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self._buckets: dict[tuple[int, int], deque[float]] = {}
        self._max_keys = max_keys

    def record_and_check(
        self,
        chat_id: int,
        user_id: int,
        limit: int,
        window_seconds: int,
        now: float | None = None,
    ) -> bool:
        """Record a message timestamp and return True if the user exceeded `limit`."""
        ts = time.monotonic() if now is None else now
        key = (chat_id, user_id)
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_keys:
                self._prune(ts, max(window_seconds, 60))
            bucket = deque()
            self._buckets[key] = bucket

        cutoff = ts - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        bucket.append(ts)
        return len(bucket) > limit

    def _prune(self, now: float, stale_after: int) -> None:
        cutoff = now - stale_after
        stale_keys = [
            k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff
        ]
        for k in stale_keys:
            del self._buckets[k]
        # Hard cap fallback to keep memory bounded
        if len(self._buckets) >= self._max_keys:
            excess = len(self._buckets) - (self._max_keys // 2)
            for k in list(self._buckets.keys())[:excess]:
                del self._buckets[k]

    def clear_user(self, chat_id: int, user_id: int) -> None:
        self._buckets.pop((chat_id, user_id), None)


class RepeatTracker:
    """In-memory consecutive duplicate message tracker keyed by (chat_id, user_id)."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self._state: dict[tuple[int, int], tuple[str, int]] = {}
        self._max_keys = max_keys

    def record_and_check(
        self,
        chat_id: int,
        user_id: int,
        signature: str,
        limit: int,
    ) -> bool:
        """Return True if the user sent `limit` consecutive identical signatures."""
        if not signature or limit < 2:
            return False
        key = (chat_id, user_id)
        prev = self._state.get(key)
        if prev is not None and prev[0] == signature:
            count = prev[1] + 1
        else:
            if key not in self._state and len(self._state) >= self._max_keys:
                excess = len(self._state) - (self._max_keys // 2)
                for k in list(self._state.keys())[:excess]:
                    del self._state[k]
            count = 1
        self._state[key] = (signature, count)
        return count >= limit

    def clear_user(self, chat_id: int, user_id: int) -> None:
        self._state.pop((chat_id, user_id), None)


class Detector:
    """12-layer short-circuiting rule & regex detection pipeline."""

    def __init__(
        self,
        flood_tracker: FloodTracker | None = None,
        repeat_tracker: RepeatTracker | None = None,
    ) -> None:
        self.flood_tracker = flood_tracker or FloodTracker()
        self.repeat_tracker = repeat_tracker or RepeatTracker()

    def check(
        self,
        msg: MessageInput,
        settings: Mapping[str, Any],
        *,
        custom_keywords: Sequence[str] = (),
        custom_regexes: Sequence[str] = (),
        whitelist_usernames: set[str] | frozenset[str] = frozenset(),
        dry_run: bool = False,
    ) -> DetectionResult:
        """Run the 12-layer detection pipeline in exact short-circuit order."""

        # Layer 1: Master switch
        if not int(settings.get("enabled", 1)):
            return DetectionResult(blocked=False)

        # Layer 2: Channel / sender_chat spoofing
        if int(settings.get("block_sender_chat", 1)) and msg.is_sender_chat:
            return DetectionResult(
                blocked=True,
                rule="block_sender_chat",
                reason="禁止使用频道马甲发言",
                delete_only=True,
            )

        # Layer 3: Forwarded messages
        if int(settings.get("block_forwards", 1)) and msg.is_forwarded:
            return DetectionResult(
                blocked=True,
                rule="block_forwards",
                reason="禁止发送转发消息",
                delete_only=True,
            )

        # Layer 4: Inline bot cards (via_bot)
        if int(settings.get("block_via_bot", 1)) and msg.via_bot:
            return DetectionResult(
                blocked=True,
                rule="block_via_bot",
                reason="禁止发送内联机器人卡片",
                delete_only=True,
            )

        # Layer 5: Media restriction (photo / video / document / sticker / voice)
        if msg.has_media:
            cat = msg.media_category
            if not cat:
                if msg.media_type in ("图片", "动图"):
                    cat = "photo"
                elif msg.media_type in ("视频", "视频消息"):
                    cat = "video"
                elif msg.media_type == "贴纸":
                    cat = "sticker"
                elif msg.media_type in ("语音", "音频"):
                    cat = "voice"
                else:
                    cat = "document"
            rule_key = f"block_{cat}"
            fallback = settings.get("block_media", 1)
            if int(settings.get(rule_key, fallback)):
                media_label = msg.media_type or {
                    "photo": "图片",
                    "video": "视频",
                    "document": "文档",
                    "sticker": "贴纸",
                    "voice": "语音",
                }.get(cat, "媒体文件")
                return DetectionResult(
                    blocked=True,
                    rule=rule_key,
                    reason=f"禁止发送{media_label}",
                    detail=msg.media_type,
                    delete_only=True,
                )

        # Layer 6: Sliding window flood protection (skipped on dry_run / /test)
        flood_count = int(settings.get("flood_count", 5))
        flood_window = int(settings.get("flood_window", 10))
        if not dry_run and flood_count > 0 and flood_window > 0:
            if self.flood_tracker.record_and_check(
                msg.chat_id,
                msg.user_id,
                limit=flood_count,
                window_seconds=flood_window,
                now=msg.timestamp,
            ):
                return DetectionResult(
                    blocked=True,
                    rule="flood",
                    reason=f"刷屏过快（{flood_window}秒内超过{flood_count}条）",
                )

        raw_text = msg.text or ""
        normalized = normalize_text(raw_text)
        compacted = compact_text(raw_text)

        # Layer 6b: Consecutive identical message protection (skipped on dry_run / /test)
        repeat_limit = int(settings.get("repeat_limit", 4))
        if not dry_run and repeat_limit >= 2 and raw_text:
            sig = compacted or normalized
            if self.repeat_tracker.record_and_check(
                msg.chat_id, msg.user_id, sig, repeat_limit
            ):
                return DetectionResult(
                    blocked=True,
                    rule="repeat",
                    reason=f"禁止连续复读相同内容（已达{repeat_limit}条）",
                )

        # Layer 7: External links, hidden hyperlinks, and spaced t.me links
        block_links = int(settings.get("block_links", 1))
        if block_links:
            for ent in msg.entities:
                if ent.type in ("url", "text_link"):
                    return DetectionResult(
                        blocked=True,
                        rule="block_links",
                        reason="禁止发送外部链接或隐藏超链接",
                        detail=ent.url or ent.text or ent.type,
                        delete_only=True,
                    )
            m = SPACED_TG_LINK_RE.search(normalized)
            if m:
                return DetectionResult(
                    blocked=True,
                    rule="block_links",
                    reason="禁止发送外部链接或电报链接",
                    detail=m.group(0),
                    delete_only=True,
                )

        # Layer 8: Unauthorized @mentions
        if int(settings.get("block_mentions", 1)):
            wl = {u.lstrip("@").lower() for u in whitelist_usernames}
            mentioned: list[str] = []
            for ent in msg.entities:
                if ent.type == "mention" and ent.text:
                    mentioned.append(ent.text.lstrip("@").lower())
            for m in MENTION_RE.finditer(raw_text):
                mentioned.append(m.group(1).lower())
            for uname in mentioned:
                if uname and uname not in wl:
                    return DetectionResult(
                        blocked=True,
                        rule="block_mentions",
                        reason="禁止提及未授权账号",
                        detail=f"@{uname}",
                        delete_only=True,
                    )

        # Layer 9: Length and line-count limits
        max_length = int(settings.get("max_length", 60))
        max_lines = int(settings.get("max_lines", 3))
        if raw_text:
            visible_text = _INVISIBLE_STRIP_RE.sub("", raw_text).strip()
            if max_length > 0 and len(visible_text) > max_length:
                return DetectionResult(
                    blocked=True,
                    rule="max_length",
                    reason=f"消息字数超限（{len(visible_text)}/{max_length}）",
                    detail=str(len(visible_text)),
                )
            if max_lines > 0:
                non_empty_lines = sum(
                    1 for line in visible_text.splitlines() if line.strip()
                )
                if non_empty_lines > max_lines:
                    return DetectionResult(
                        blocked=True,
                        rule="max_lines",
                        reason=f"消息行数超限（{non_empty_lines}/{max_lines}）",
                        detail=str(non_empty_lines),
                    )

        # Layer 10: Forbidden keywords (built-in + group custom) on compact_text
        use_builtin_kw = int(settings.get("builtin_keywords", 1))
        if use_builtin_kw and compacted:
            for kw in BUILTIN_KEYWORDS:
                if kw in compacted:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_keyword",
                        reason="命中内置违禁词",
                        detail=kw,
                    )
        if custom_keywords and (compacted or normalized):
            for raw_kw in custom_keywords:
                ckw = compact_text(raw_kw)
                if ckw:
                    if ckw in compacted:
                        return DetectionResult(
                            blocked=True,
                            rule="custom_keyword",
                            reason="命中群自定义违禁词",
                            detail=raw_kw,
                        )
                else:
                    nkw = normalize_text(raw_kw)
                    if nkw and nkw in normalized:
                        return DetectionResult(
                            blocked=True,
                            rule="custom_keyword",
                            reason="命中群自定义违禁词",
                            detail=raw_kw,
                        )

        # Layer 11: Built-in & custom regex rules
        if raw_text:
            # 11.1 External domain / bare link regex (controlled by block_links)
            if block_links:
                m = EXTERNAL_DOMAIN_RE.search(normalized)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_link",
                        reason="命中外部域名/链接规则",
                        detail=m.group(0),
                    )

            # 11.2 Contact diversion regex on normalized text
            if int(settings.get("builtin_contact", 1)):
                m = CONTACT_NORMALIZED_RE.search(normalized)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_contact",
                        reason="命中引流联系方式规则",
                        detail=m.group(0),
                    )

                # 11.3 Compact-form contact diversion regex on compact_text
                m = CONTACT_COMPACT_RE.search(compacted)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_contact_compact",
                        reason="命中拆字引流联系方式规则",
                        detail=m.group(0),
                    )

            # 11.4 Phone number regex (normalized + Chinese numeral digits)
            if int(settings.get("builtin_phone", 1)):
                m = PHONE_NORMALIZED_RE.search(normalized)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_phone",
                        reason="命中手机号引流规则",
                        detail=m.group(0),
                    )
                digits_text = normalize_digits_text(raw_text)
                m = PHONE_DIGITS_RE.search(digits_text)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_phone_digits",
                        reason="命中变体手机号引流规则",
                        detail=m.group(0),
                    )

            # 11.5 Crypto wallets (MUST run on raw_text before lowercasing!)
            if int(settings.get("builtin_trc20", 1)):
                m = TRC20_WALLET_RE.search(raw_text)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_trc20",
                        reason="命中 TRC20 钱包地址",
                        detail=m.group(0),
                    )
            if int(settings.get("builtin_erc20", 1)):
                m = ERC20_WALLET_RE.search(raw_text)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="builtin_regex_erc20",
                        reason="命中 ERC20 钱包地址",
                        detail=m.group(0),
                    )

            # 11.6 Group custom regex rules (protected against invalid patterns)
            for pattern in custom_regexes:
                try:
                    compiled = re.compile(pattern)
                except re.error:
                    continue
                m = compiled.search(raw_text) or compiled.search(normalized)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="custom_regex",
                        reason="命中群自定义正则",
                        detail=pattern,
                    )

        # Layer 12: Sender profile (full_name + username) inspection
        if int(settings.get("check_profile", 1)):
            profile_raw = f"{msg.sender_full_name} {msg.sender_username}".strip()
            if profile_raw:
                profile_norm = normalize_text(profile_raw)
                m = PROFILE_LINK_RE.search(profile_norm)
                if m:
                    return DetectionResult(
                        blocked=True,
                        rule="check_profile",
                        reason="用户昵称/用户名含广告链接",
                        detail=m.group(0),
                        delete_only=True,
                    )
                profile_compact = compact_text(profile_raw)
                if use_builtin_kw:
                    for kw in BUILTIN_KEYWORDS:
                        if kw in profile_compact:
                            return DetectionResult(
                                blocked=True,
                                rule="check_profile",
                                reason="用户昵称/用户名含违禁词",
                                detail=kw,
                                delete_only=True,
                            )
                for raw_kw in custom_keywords:
                    ckw = compact_text(raw_kw)
                    if ckw and ckw in profile_compact:
                        return DetectionResult(
                            blocked=True,
                            rule="check_profile",
                            reason="用户昵称/用户名含群违禁词",
                            detail=raw_kw,
                            delete_only=True,
                        )

        return DetectionResult(blocked=False)
