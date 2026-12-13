"""Group-only quick shortcut commands & chat membership tracking for DaddyKillerBOT."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import ChatMemberUpdatedFilter, Command, CommandObject, JOIN_TRANSITION, LEAVE_TRANSITION
from aiogram.types import (
    ChatMemberUpdated,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from admin_cache import AdminCache
from config import Config
from db import Database
from detector import Detector

logger = logging.getLogger(__name__)

_cached_bot_username: str | None = None


async def _get_bot_username(bot: Bot) -> str:
    global _cached_bot_username
    if _cached_bot_username is None:
        me = await bot.get_me()
        _cached_bot_username = me.username or ""
    return _cached_bot_username


async def _panel_button_markup(bot: Bot, chat_id: int) -> InlineKeyboardMarkup:
    uname = await _get_bot_username(bot)
    url = f"https://t.me/{uname}?start=g_{chat_id}" if uname else "https://t.me/"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚙️ 打开机器人设置面板", url=url)]
        ]
    )


async def _is_authorized(
    message: Message,
    bot: Bot,
    config: Config,
    db: Database,
    admin_cache: AdminCache,
) -> bool:
    # Anonymous admin (Telegram masks real user_id as GroupAnonymousBot 1087968824)
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    user = message.from_user
    if user is None:
        return False
    return user.id in config.super_admins or user.id in db.get_bot_admins(0)


def _extract_target_from_command(
    message: Message,
    args: str,
) -> tuple[str | None, int | str | None]:
    arg = args.strip().split()[0] if args.strip() else ""
    if arg:
        if arg.startswith("@"):
            uname = arg.lstrip("@").strip().lower()
            return ("username", uname) if uname else (None, None)
        if arg.isdigit():
            return ("user_id", int(arg))
        if re.fullmatch(r"[a-zA-Z0-9_]{3,32}", arg):
            return ("username", arg.lower())
        return (None, None)

    reply = message.reply_to_message
    if reply and reply.from_user:
        return ("user_id", reply.from_user.id)

    return (None, None)


def create_commands_router(
    config: Config,
    db: Database,
    detector: Detector,
    admin_cache: AdminCache,
) -> Router:
    router = Router(name="group_shortcuts")
    background_tasks: set[asyncio.Task[Any]] = set()

    async def _delete_later(messages: tuple[Message, ...], delay: int) -> None:
        try:
            await asyncio.sleep(delay)
            for msg in messages:
                try:
                    await msg.delete()
                except TelegramAPIError:
                    pass
        except Exception:
            logger.debug("Auto-delete shortcut message failed", exc_info=True)

    async def _reply_auto_delete(
        message: Message,
        text: str,
        *,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        notice = await message.reply(
            text, reply_markup=reply_markup, parse_mode="HTML"
        )
        delay = config.notice_delete_seconds
        if delay > 0:
            task = asyncio.create_task(_delete_later((notice, message), delay))
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)

    @router.my_chat_member(ChatMemberUpdatedFilter(member_status_changed=JOIN_TRANSITION))
    async def on_bot_joined(event: ChatMemberUpdated, bot: Bot) -> None:
        if event.chat.type in ("group", "supergroup"):
            actor_id = event.from_user.id if event.from_user else 0
            is_global = (
                actor_id in config.super_admins
                or actor_id in db.get_bot_admins(0)
            )
            if not is_global:
                logger.warning(
                    "Unauthorized user %s added bot to chat %s (%s); leaving.",
                    actor_id,
                    event.chat.id,
                    event.chat.title,
                )
                db.remove_group(event.chat.id)
                admin_cache.invalidate(event.chat.id)
                try:
                    await bot.leave_chat(event.chat.id)
                except TelegramAPIError:
                    pass
                return
            db.upsert_group(event.chat.id, event.chat.title or "")
            admin_cache.invalidate(event.chat.id)

    @router.my_chat_member(ChatMemberUpdatedFilter(member_status_changed=LEAVE_TRANSITION))
    async def on_bot_left(event: ChatMemberUpdated) -> None:
        if event.chat.type in ("group", "supergroup"):
            db.remove_group(event.chat.id)
            admin_cache.invalidate(event.chat.id)

    # All group commands below apply only to group/supergroup
    group_filter = F.chat.type.in_({"group", "supergroup"})

    async def _auth(message: Message, bot: Bot) -> bool:
        return await _is_authorized(message, bot, config, db, admin_cache)

    @router.message(group_filter, Command("status"))
    async def cmd_status(message: Message, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        chat_id = message.chat.id
        db.upsert_group(chat_id, message.chat.title or "")
        s = db.get_settings(chat_id)
        stats = db.get_stats(chat_id)
        wl_count = len(db.get_whitelist_users(chat_id)) + len(db.get_whitelist_usernames(chat_id))
        state = "✅ 运行中" if int(s["enabled"]) else "⏸ 已暂停"
        kb = await _panel_button_markup(bot, chat_id)
        await _reply_auto_delete(
            message,
            f"<b>📊 群状态</b>：{state} | 处置：<code>{html.escape(str(s['action']))}</code>\n"
            f"• 白名单：{wl_count} | 违禁词：{len(db.get_effective_keywords(chat_id))} | 正则：{len(db.get_effective_regexes(chat_id))}\n"
            f"• 累计拦截：删帖 {stats.deleted_count} / 禁言 {stats.muted_count} / 永久禁言 {stats.banned_count}",
            reply_markup=kb,
        )

    @router.message(group_filter, Command("wl", "whitelist"))
    async def cmd_wl(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            db.add_whitelist_user(message.chat.id, target)
            await _reply_auto_delete(
                message,
                f"✅ 已将用户 ID <code>{target}</code> 加入白名单（违规已清零）。",
            )
        elif kind == "username" and isinstance(target, str):
            db.add_whitelist_username(message.chat.id, target)
            await _reply_auto_delete(
                message,
                f"✅ 已将 <code>@{html.escape(target)}</code> 加入白名单。",
            )
        else:
            kb = await _panel_button_markup(bot, message.chat.id)
            await _reply_auto_delete(
                message,
                "用法：回复某人消息发送 <code>/wl</code>，或 <code>/wl @username</code>",
                reply_markup=kb,
            )

    @router.message(group_filter, Command("unwl", "unwhitelist"))
    async def cmd_unwl(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            ok = db.remove_whitelist_user(message.chat.id, target)
            msg = (
                f"✅ 已将用户 ID <code>{target}</code> 移出白名单。"
                if ok
                else f"⚠️ 用户 ID <code>{target}</code> 不在白名单中。"
            )
            await _reply_auto_delete(message, msg)
        elif kind == "username" and isinstance(target, str):
            ok = db.remove_whitelist_username(message.chat.id, target)
            msg = (
                f"✅ 已将 <code>@{html.escape(target)}</code> 移出白名单。"
                if ok
                else f"⚠️ <code>@{html.escape(target)}</code> 不在白名单中。"
            )
            await _reply_auto_delete(message, msg)
        else:
            await _reply_auto_delete(
                message,
                "用法：回复某人消息发送 <code>/unwl</code>，或 <code>/unwl @username</code>",
            )

    @router.message(group_filter, Command("addadmin"))
    async def cmd_addadmin(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            db.add_bot_admin(message.chat.id, target)
            db.add_panel_user(target)
            await _reply_auto_delete(
                message,
                f"✅ 已授权用户 ID <code>{target}</code> 为本群机器人管理员。",
            )
        else:
            await _reply_auto_delete(
                message,
                "用法：回复某人消息发送 <code>/addadmin</code>，或 <code>/addadmin 用户数字ID</code>",
            )

    @router.message(group_filter, Command("deladmin"))
    async def cmd_deladmin(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            ok = db.remove_bot_admin(message.chat.id, target)
            msg = (
                f"✅ 已移除本群机器人管理员 <code>{target}</code>。"
                if ok
                else f"⚠️ 用户 ID <code>{target}</code> 不在授权管理员列表中。"
            )
            await _reply_auto_delete(message, msg)
        else:
            await _reply_auto_delete(
                message,
                "用法：回复某人消息发送 <code>/deladmin</code>，或 <code>/deladmin 用户数字ID</code>",
            )

    @router.message(group_filter, Command("gkey"))
    async def cmd_gkey(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        raw = (command.args or "").strip()
        if not raw:
            await _reply_auto_delete(
                message,
                "用法：<code>/gkey 违禁词</code>（支持空格或逗号批量添加至全局词库）",
            )
            return
        words = [w.strip() for w in re.split(r"[\s,，]+", raw) if w.strip()]
        unique_words = list(dict.fromkeys(words))
        added = sum(1 for w in unique_words if db.add_keyword(0, w))
        skipped = len(unique_words) - added
        await _reply_auto_delete(
            message,
            f"✅ 已加入全局违禁词库：新增 {added} 条（去重跳过 {skipped} 条）。",
        )

    @router.message(group_filter, Command("gmute"))
    async def cmd_gmute(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        chat_id = message.chat.id
        db.upsert_group(chat_id, message.chat.title or "")
        reply = message.reply_to_message
        target_id: int | None = None
        target_name = ""

        arg = (command.args or "").strip().split()[0] if (command.args or "").strip() else ""
        if arg.isdigit():
            target_id = int(arg)
            target_name = str(target_id)
        elif reply and reply.from_user:
            target_id = reply.from_user.id
            target_name = reply.from_user.full_name

        if target_id is None:
            await _reply_auto_delete(
                message,
                "用法：回复目标用户的消息发送 <code>/gmute</code>，或 <code>/gmute 用户数字ID</code>",
            )
            return

        if (
            target_id in config.super_admins
            or target_id in db.get_bot_admins(0)
            or target_id in db.get_bot_admins(chat_id)
        ):
            await _reply_auto_delete(message, "⚠️ 目标为授权管理员，无法全局禁言。")
            return

        db.add_global_mute(target_id)
        if reply:
            try:
                await reply.delete()
            except TelegramAPIError:
                pass
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target_id,
                permissions=ChatPermissions(can_send_messages=False),
            )
            db.record_stat(chat_id, deleted=1 if reply else 0, banned=1)
        except TelegramAPIError as exc:
            logger.warning("Failed to restrict globally muted user %s in %s: %s", target_id, chat_id, exc)

        await _reply_auto_delete(
            message,
            f"🔇 已将 <b>{html.escape(target_name)}</b> (<code>{target_id}</code>) 加入全局永久禁言名单，所有托管群同步生效。",
        )

    return router
