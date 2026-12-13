"""Group message & edited_message moderation router for DaddyKillerBOT."""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatPermissions, Message

from admin_cache import AdminCache
from config import Config
from db import Database
from detector import Detector, EntityInfo, MessageInput

logger = logging.getLogger(__name__)

# Media attributes grouped into photo / video / document / sticker / voice categories
_RESTRICTED_MEDIA_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("photo", "photo", "图片"),
    ("animation", "photo", "动图"),
    ("video", "video", "视频"),
    ("video_note", "video", "视频消息"),
    ("document", "document", "文档"),
    ("contact", "document", "名片"),
    ("sticker", "sticker", "贴纸"),
    ("voice", "voice", "语音"),
    ("audio", "voice", "音频"),
)

# Extra non-service content fields (so we know a message isn't a pure system service event)
_OTHER_CONTENT_FIELDS: tuple[str, ...] = (
    "location",
    "venue",
    "poll",
    "dice",
    "story",
    "game",
    "invoice",
)


def _detect_media(message: Message) -> tuple[bool, str, str]:
    for attr, category, label in _RESTRICTED_MEDIA_FIELDS:
        if getattr(message, attr, None):
            return True, category, label
    return False, "", ""


def _is_service_message(message: Message) -> bool:
    """Return True if the message is a system service event with no user content/media."""
    if message.text or message.caption:
        return False
    has_media, _, _ = _detect_media(message)
    if has_media:
        return False
    for attr in _OTHER_CONTENT_FIELDS:
        if getattr(message, attr, None):
            return False
    return True


def _build_message_input(message: Message) -> MessageInput:
    """Convert an aiogram Message into a pure, decoupled MessageInput."""
    text = message.text or message.caption or ""
    raw_entities = message.entities if message.text is not None else message.caption_entities
    entities: list[EntityInfo] = []
    if raw_entities and text:
        for ent in raw_entities:
            if ent.type in ("url", "text_link", "mention"):
                entities.append(
                    EntityInfo(
                        type=ent.type,
                        text=ent.extract_from(text),
                        url=ent.url or "",
                    )
                )

    has_media, media_category, media_type = _detect_media(message)
    is_sender_chat = bool(
        message.sender_chat is not None and message.sender_chat.id != message.chat.id
    )

    user = message.from_user
    full_name = user.full_name if user else ""
    username = (user.username or "") if user else ""
    user_id = user.id if user else 0

    return MessageInput(
        chat_id=message.chat.id,
        user_id=user_id,
        text=text,
        entities=entities,
        has_media=has_media,
        media_type=media_type,
        media_category=media_category,
        is_forwarded=message.forward_origin is not None,
        via_bot=message.via_bot is not None,
        is_sender_chat=is_sender_chat,
        sender_full_name=full_name,
        sender_username=username,
    )


def create_moderation_router(
    config: Config,
    db: Database,
    detector: Detector,
    admin_cache: AdminCache,
) -> Router:
    router = Router(name="moderation")
    background_tasks: set[asyncio.Task[Any]] = set()

    async def _delete_notice_later(notice: Message, delay: int) -> None:
        try:
            await asyncio.sleep(delay)
            await notice.delete()
        except TelegramAPIError:
            pass
        except Exception:
            logger.debug("Auto-delete notice failed", exc_info=True)

    def _schedule_notice_delete(notice: Message, delay: int) -> None:
        if delay <= 0:
            return
        task = asyncio.create_task(_delete_notice_later(notice, delay))
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)

    async def _is_exempt(message: Message, bot: Bot) -> bool:
        chat_id = message.chat.id

        # Anonymous admin posting as the group itself
        if message.sender_chat and message.sender_chat.id == chat_id:
            return True

        # Automatic forward from linked channel (Telegram system account 777000)
        if message.is_automatic_forward:
            return True

        user = message.from_user
        if user is None:
            return False

        # 1. SUPER_ADMINS & dynamic bot admins (global + per-group)
        if (
            user.id in config.super_admins
            or user.id in db.get_bot_admins(0)
            or user.id in db.get_bot_admins(chat_id)
        ):
            return True

        # 2. Group + global whitelist_users
        if user.id in db.get_effective_whitelist_users(chat_id):
            return True

        # 3. Group + global whitelist_usernames (case-insensitive; e.g. search bots)
        if user.username and user.username.lower() in db.get_effective_whitelist_usernames(
            chat_id
        ):
            return True

        # 4. Group owner / administrators (120s TTL cache)
        if await admin_cache.is_admin(bot, chat_id, user.id):
            return True

        return False

    async def _handle_group_message(message: Message, bot: Bot) -> None:
        db.upsert_group(message.chat.id, message.chat.title or "")
        if _is_service_message(message):
            return

        if await _is_exempt(message, bot):
            return

        chat_id = message.chat.id
        settings = db.get_settings(chat_id)
        if not int(settings.get("enabled", 1)):
            return

        msg_input = _build_message_input(message)
        wl_usernames = db.get_effective_whitelist_usernames(
            chat_id
        ) | await admin_cache.get_admin_usernames(bot, chat_id)
        result = detector.check(
            msg_input,
            settings,
            custom_keywords=db.get_effective_keywords(chat_id),
            custom_regexes=db.get_effective_regexes(chat_id),
            whitelist_usernames=wl_usernames,
        )
        if not result.blocked:
            return

        # Step 1: Delete offending message first; abort punishment if deletion fails
        try:
            await message.delete()
        except TelegramAPIError as exc:
            logger.warning(
                "Failed to delete message %s in chat %s (rule=%s): %s",
                message.message_id,
                chat_id,
                result.rule,
                exc,
            )
            return

        action_label = "已删除消息"

        # Switch-based rules (block_links, block_media, etc.) are delete-only: no strikes/mute/ban
        if result.delete_only:
            db.record_stat(chat_id, deleted=1)
            action_label = "已删除消息（仅删帖）"
            if message.sender_chat and message.sender_chat.id != chat_id:
                target_display = html.escape(
                    message.sender_chat.title or str(message.sender_chat.id)
                )
            else:
                user = message.from_user
                target_display = html.escape(user.full_name) if user else "未知用户"
        # Step 2: Channel sender_chat spoofing -> ban sender chat directly
        elif message.sender_chat and message.sender_chat.id != chat_id:
            banned_inc = 0
            try:
                await bot.ban_chat_sender_chat(chat_id, message.sender_chat.id)
                banned_inc = 1
                action_label = "已删帖并封禁频道马甲"
            except TelegramAPIError as exc:
                logger.warning(
                    "Failed to ban sender_chat %s in chat %s: %s",
                    message.sender_chat.id,
                    chat_id,
                    exc,
                )
            db.record_stat(chat_id, deleted=1, banned=banned_inc)
            target_display = html.escape(message.sender_chat.title or str(message.sender_chat.id))
        else:
            # Step 3: Regular user -> increment strikes & apply punishment
            user = message.from_user
            user_id = user.id if user else 0
            strikes = db.increment_strike(chat_id, user_id) if user_id else 0

            action = str(settings.get("action", "delete_mute"))
            warn_before_ban = int(settings.get("warn_before_ban", 3))
            mute_minutes = int(settings.get("mute_minutes", 60))

            muted_inc = 0
            banned_inc = 0

            if user_id and (
                action == "delete_ban"
                or (warn_before_ban > 0 and strikes >= warn_before_ban)
            ):
                try:
                    await bot.ban_chat_member(chat_id, user_id)
                    banned_inc = 1
                    action_label = f"已封禁（累计违规 {strikes} 次）"
                except TelegramAPIError as exc:
                    logger.warning("Failed to ban user %s in chat %s: %s", user_id, chat_id, exc)
            elif user_id and action == "delete_mute":
                try:
                    await bot.restrict_chat_member(
                        chat_id=chat_id,
                        user_id=user_id,
                        permissions=ChatPermissions(can_send_messages=False),
                        until_date=timedelta(minutes=mute_minutes),
                    )
                    muted_inc = 1
                    action_label = f"已禁言 {mute_minutes} 分钟（违规 {strikes} 次）"
                except TelegramAPIError as exc:
                    logger.warning(
                        "Failed to mute user %s in chat %s: %s", user_id, chat_id, exc
                    )

            db.record_stat(chat_id, deleted=1, muted=muted_inc, banned=banned_inc)
            target_display = html.escape(user.full_name) if user else "未知用户"

        logger.info(
            "Blocked in chat=%s user=%s rule=%s action=%s detail=%s",
            chat_id,
            msg_input.user_id,
            result.rule,
            action_label,
            result.detail,
        )

        # Step 4: Optional auto-deleting notification
        if int(settings.get("notify_delete", 1)):
            try:
                notice = await bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"🛡 已拦截 <b>{target_display}</b>：{html.escape(result.reason)}\n"
                        f"处置：{html.escape(action_label)}"
                    ),
                    parse_mode="HTML",
                )
                _schedule_notice_delete(notice, config.notice_delete_seconds)
            except TelegramAPIError as exc:
                logger.warning("Failed to send delete notice in chat %s: %s", chat_id, exc)

    @router.message(F.chat.type.in_({"group", "supergroup"}))
    async def on_group_message(message: Message, bot: Bot) -> None:
        await _handle_group_message(message, bot)

    @router.edited_message(F.chat.type.in_({"group", "supergroup"}))
    async def on_group_edited_message(message: Message, bot: Bot) -> None:
        await _handle_group_message(message, bot)

    return router
