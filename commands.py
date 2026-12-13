"""Group-only quick shortcut commands & chat membership tracking for DaddyKillerBOT."""

from __future__ import annotations

import html
import logging
import re
from datetime import timedelta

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
from detector import Detector, EntityInfo, MessageInput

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
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    user = message.from_user
    if user is None:
        return False
    return (
        user.id in config.super_admins
        or user.id in db.get_bot_admins(0)
        or user.id in db.get_bot_admins(message.chat.id)
    )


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

    @router.message(group_filter, Command("start", "help", "panel", "settings", "set", "addword", "delword", "words", "addregex", "delregex", "regexes"))
    async def cmd_open_panel(message: Message, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        kb = await _panel_button_markup(bot, message.chat.id)
        await message.reply(
            "⚙️ 所有配置（开关 / 阈值 / 词库 / 正则 / 白名单 / 管理员）均在<b>机器人私聊面板</b>操作。\n\n"
            "<b>群内快捷命令</b>：\n"
            "• <code>/status</code> — 查看群状态\n"
            "• <code>/wl [id|@用户名]</code> · <code>/unwl</code> — 快捷白名单\n"
            "• <code>/addadmin [id]</code> · <code>/deladmin [id]</code> — 快捷管理本群机器人管理员\n"
            "• <code>/del</code> · <code>/mute [分]</code> · <code>/pmute</code> · <code>/unmute</code> — 回复消息快捷处置\n"
            "• <code>/test &lt;文本&gt;</code> — 快速测试拦截",
            reply_markup=kb,
            parse_mode="HTML",
        )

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
        await message.reply(
            f"<b>📊 群状态</b>：{state} | 处置：<code>{html.escape(str(s['action']))}</code>\n"
            f"• 白名单：{wl_count} | 违禁词：{len(db.get_effective_keywords(chat_id))} | 正则：{len(db.get_effective_regexes(chat_id))}\n"
            f"• 累计拦截：删帖 {stats.deleted_count} / 禁言 {stats.muted_count} / 永久禁言 {stats.banned_count}",
            reply_markup=kb,
            parse_mode="HTML",
        )

    @router.message(group_filter, Command("wl", "whitelist"))
    async def cmd_wl(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        db.upsert_group(message.chat.id, message.chat.title or "")
        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            db.add_whitelist_user(message.chat.id, target)
            await message.reply(
                f"✅ 已将用户 ID <code>{target}</code> 加入白名单（违规已清零）。",
                parse_mode="HTML",
            )
        elif kind == "username" and isinstance(target, str):
            db.add_whitelist_username(message.chat.id, target)
            await message.reply(
                f"✅ 已将 <code>@{html.escape(target)}</code> 加入白名单。",
                parse_mode="HTML",
            )
        else:
            kb = await _panel_button_markup(bot, message.chat.id)
            await message.reply(
                "用法：回复某人消息发送 <code>/wl</code>，或 <code>/wl @username</code>",
                reply_markup=kb,
                parse_mode="HTML",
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
            await message.reply(msg, parse_mode="HTML")
        elif kind == "username" and isinstance(target, str):
            ok = db.remove_whitelist_username(message.chat.id, target)
            msg = (
                f"✅ 已将 <code>@{html.escape(target)}</code> 移出白名单。"
                if ok
                else f"⚠️ <code>@{html.escape(target)}</code> 不在白名单中。"
            )
            await message.reply(msg, parse_mode="HTML")
        else:
            await message.reply(
                "用法：回复某人消息发送 <code>/unwl</code>，或 <code>/unwl @username</code>",
                parse_mode="HTML",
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
            await message.reply(
                f"✅ 已授权用户 ID <code>{target}</code> 为本群机器人管理员。",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                "用法：回复某人消息发送 <code>/addadmin</code>，或 <code>/addadmin 用户数字ID</code>",
                parse_mode="HTML",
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
            await message.reply(msg, parse_mode="HTML")
        else:
            await message.reply(
                "用法：回复某人消息发送 <code>/deladmin</code>，或 <code>/deladmin 用户数字ID</code>",
                parse_mode="HTML",
            )

    @router.message(group_filter, Command("del"))
    async def cmd_del(message: Message, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        reply = message.reply_to_message
        if not reply:
            await message.reply("请回复需要删除的消息后发送 <code>/del</code>。", parse_mode="HTML")
            return
        try:
            await reply.delete()
            await message.delete()
        except TelegramAPIError as exc:
            logger.warning("Shortcut /del failed in chat %s: %s", message.chat.id, exc)

    @router.message(group_filter, Command("mute"))
    async def cmd_mute(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        reply = message.reply_to_message
        if not reply or not reply.from_user:
            await message.reply("请回复目标用户的消息后发送 <code>/mute [分钟]</code>。", parse_mode="HTML")
            return
        chat_id = message.chat.id
        settings = db.get_settings(chat_id)
        minutes = int(settings.get("mute_minutes", 60))
        arg = (command.args or "").strip()
        if arg.isdigit() and int(arg) > 0:
            minutes = int(arg)

        target = reply.from_user
        try:
            await reply.delete()
        except TelegramAPIError:
            pass
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=timedelta(minutes=minutes),
            )
            db.record_stat(chat_id, deleted=1, muted=1)
            await message.reply(
                f"🔇 已禁言 <b>{html.escape(target.full_name)}</b> {minutes} 分钟。",
                parse_mode="HTML",
            )
        except TelegramAPIError as exc:
            await message.reply(f"❌ 禁言失败：{html.escape(str(exc))}", parse_mode="HTML")

    @router.message(group_filter, Command("pmute"))
    async def cmd_pmute(message: Message, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        reply = message.reply_to_message
        if not reply or not reply.from_user:
            await message.reply("请回复目标用户的消息后发送 <code>/pmute</code>。", parse_mode="HTML")
            return
        chat_id = message.chat.id
        target = reply.from_user
        try:
            await reply.delete()
        except TelegramAPIError:
            pass
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target.id,
                permissions=ChatPermissions(can_send_messages=False),
            )
            db.record_stat(chat_id, deleted=1, banned=1)
            await message.reply(
                f"🔒 已永久禁言 <b>{html.escape(target.full_name)}</b>。",
                parse_mode="HTML",
            )
        except TelegramAPIError as exc:
            await message.reply(f"❌ 永久禁言失败：{html.escape(str(exc))}", parse_mode="HTML")

    @router.message(group_filter, Command("unmute"))
    async def cmd_unmute(message: Message, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        reply = message.reply_to_message
        if not reply or not reply.from_user:
            await message.reply("请回复目标用户的消息后发送 <code>/unmute</code>。", parse_mode="HTML")
            return
        chat_id = message.chat.id
        target = reply.from_user
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target.id,
                permissions=ChatPermissions(
                    can_send_messages=True,
                    can_send_audios=True,
                    can_send_documents=True,
                    can_send_photos=True,
                    can_send_videos=True,
                    can_send_video_notes=True,
                    can_send_voice_notes=True,
                    can_send_polls=True,
                    can_send_other_messages=True,
                    can_add_web_page_previews=True,
                ),
            )
            db.reset_strikes(chat_id, target.id)
            db.reset_mute_strikes(chat_id, target.id)
            await message.reply(
                f"🔊 已解除 <b>{html.escape(target.full_name)}</b> 的禁言（违规记录已清零）。",
                parse_mode="HTML",
            )
        except TelegramAPIError as exc:
            await message.reply(f"❌ 解除禁言失败：{html.escape(str(exc))}", parse_mode="HTML")

    @router.message(group_filter, Command("test"))
    async def cmd_test(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _auth(message, bot):
            return
        sample = (command.args or "").strip()
        if not sample:
            await message.reply("用法：<code>/test &lt;待检测文本&gt;</code>", parse_mode="HTML")
            return

        chat_id = message.chat.id
        entities: list[EntityInfo] = []
        if message.text and message.entities:
            arg_start = message.text.find(sample)
            for ent in message.entities:
                if ent.type in ("url", "text_link", "mention") and ent.offset >= arg_start:
                    entities.append(
                        EntityInfo(
                            type=ent.type,
                            text=ent.extract_from(message.text),
                            url=ent.url or "",
                        )
                    )

        wl_usernames = db.get_effective_whitelist_usernames(
            chat_id
        ) | await admin_cache.get_admin_usernames(bot, chat_id)
        result = detector.check(
            MessageInput(chat_id=chat_id, user_id=0, text=sample, entities=entities),
            db.get_settings(chat_id),
            custom_keywords=db.get_effective_keywords(chat_id),
            custom_regexes=db.get_effective_regexes(chat_id),
            whitelist_usernames=wl_usernames,
            dry_run=True,
        )
        if result.blocked:
            detail_line = (
                f"\n• 命中：<code>{html.escape(result.detail)}</code>"
                if result.detail
                else ""
            )
            await message.reply(
                f"🚫 <b>会被拦截</b>（<code>{html.escape(result.rule)}</code>：{html.escape(result.reason)}）{detail_line}",
                parse_mode="HTML",
            )
        else:
            await message.reply("✅ <b>通过检测</b>", parse_mode="HTML")

    return router
