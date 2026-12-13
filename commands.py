"""Administrator slash commands router for DaddyKillerBOT."""

from __future__ import annotations

import html
import re
from typing import Any

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from admin_cache import AdminCache
from config import Config
from db import DEFAULT_SETTINGS, Database, validate_setting
from detector import Detector, EntityInfo, MessageInput

HELP_TEXT = (
    "<b>DaddyKillerBOT 管理命令清单</b>\n\n"
    "<code>/help</code> — 显示本帮助信息\n"
    "<code>/status</code> — 查看当前群配置、规则数、白名单数与拦截统计\n"
    "<code>/set &lt;key&gt; &lt;value&gt;</code> — 修改单个配置项（立即生效）\n"
    "<code>/addword &lt;词&gt;</code> — 添加自定义违禁词\n"
    "<code>/delword &lt;词&gt;</code> — 删除自定义违禁词\n"
    "<code>/words</code> — 查看自定义违禁词列表\n"
    "<code>/addregex &lt;正则&gt;</code> — 添加自定义正则（自动校验语法）\n"
    "<code>/delregex &lt;正则&gt;</code> — 删除自定义正则\n"
    "<code>/regexes</code> — 查看自定义正则列表\n"
    "<code>/whitelist [user_id|@username]</code> — 加白（支持回复消息，加白 ID 时清零违规）\n"
    "<code>/unwhitelist [user_id|@username]</code> — 移出白名单\n"
    "<code>/wl</code> — 查看当前群白名单\n"
    "<code>/test &lt;文本&gt;</code> — 离线模拟检测文本（不计入防刷屏）\n\n"
    "<b>常用配置项（/set）</b>：\n"
    "开关类（0/1）：<code>enabled</code>, <code>block_links</code>, <code>block_mentions</code>, "
    "<code>block_forwards</code>, <code>block_sender_chat</code>, <code>block_via_bot</code>, "
    "<code>block_media</code>, <code>check_profile</code>, <code>notify_delete</code>\n"
    "数值类：<code>max_length</code>, <code>max_lines</code>, <code>flood_count</code>, "
    "<code>flood_window</code>, <code>mute_minutes</code>, <code>warn_before_ban</code>\n"
    "处置类：<code>action</code>（<code>delete</code> / <code>delete_mute</code> / <code>delete_ban</code>）"
)


async def _is_authorized(
    message: Message,
    bot: Bot,
    config: Config,
    admin_cache: AdminCache,
) -> bool:
    """Check whether the command sender is a SUPER_ADMIN, group owner, or group admin."""
    # Anonymous group admin posting as the group itself
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True

    user = message.from_user
    if user is None:
        return False

    if user.id in config.super_admins:
        return True

    if message.chat.type in ("group", "supergroup"):
        return await admin_cache.is_admin(bot, message.chat.id, user.id)

    return False


def _is_group(message: Message) -> bool:
    return message.chat.type in ("group", "supergroup")


def _extract_target_from_command(
    message: Message,
    args: str,
) -> tuple[str | None, int | str | None]:
    """Resolve whitelist target from reply or command arguments.

    Returns ("user_id", int) | ("username", str) | (None, None).
    """
    arg = args.strip().split()[0] if args.strip() else ""
    if arg:
        if arg.startswith("@"):
            uname = arg.lstrip("@").strip().lower()
            return ("username", uname) if uname else (None, None)
        if arg.isdigit():
            return ("user_id", int(arg))
        # Bare username without @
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
    router = Router(name="commands")

    @router.message(Command("start", "help"))
    async def cmd_help(message: Message, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        await message.reply(HELP_TEXT, parse_mode="HTML")

    @router.message(Command("status"))
    async def cmd_status(message: Message, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/status</code>。", parse_mode="HTML")
            return

        chat_id = message.chat.id
        settings = db.get_settings(chat_id)
        keywords = db.get_keywords(chat_id)
        regexes = db.get_regexes(chat_id)
        wl_users = db.get_whitelist_users(chat_id)
        wl_usernames = db.get_whitelist_usernames(chat_id)
        stats = db.get_stats(chat_id)

        def _on_off(key: str) -> str:
            return "✅ 开" if int(settings[key]) else "❌ 关"

        lines = [
            f"<b>📊 DaddyKillerBOT 群状态</b> (<code>{chat_id}</code>)",
            "",
            f"• 总开关 (<code>enabled</code>): {_on_off('enabled')}",
            f"• 拦截链接 (<code>block_links</code>): {_on_off('block_links')}",
            f"• 拦截 @提及 (<code>block_mentions</code>): {_on_off('block_mentions')}",
            f"• 拦截转发 (<code>block_forwards</code>): {_on_off('block_forwards')}",
            f"• 拦截频道马甲 (<code>block_sender_chat</code>): {_on_off('block_sender_chat')}",
            f"• 拦截内联卡片 (<code>block_via_bot</code>): {_on_off('block_via_bot')}",
            f"• 拦截媒体 (<code>block_media</code>): {_on_off('block_media')}",
            f"• 检查昵称/用户名 (<code>check_profile</code>): {_on_off('check_profile')}",
            f"• 拦截提示自动销毁 (<code>notify_delete</code>): {_on_off('notify_delete')}",
            "",
            f"• 字数上限 (<code>max_length</code>): {settings['max_length']}（0=不限）",
            f"• 行数上限 (<code>max_lines</code>): {settings['max_lines']}（0=不限）",
            f"• 防刷屏 (<code>flood_count</code>/<code>flood_window</code>): "
            f"{settings['flood_count']} 条 / {settings['flood_window']} 秒",
            f"• 处置方式 (<code>action</code>): <code>{html.escape(str(settings['action']))}</code>",
            f"• 禁言时长 (<code>mute_minutes</code>): {settings['mute_minutes']} 分钟",
            f"• 累计升级封禁 (<code>warn_before_ban</code>): {settings['warn_before_ban']} 次（0=不升级）",
            "",
            f"• 自定义违禁词：{len(keywords)} 条 | 自定义正则：{len(regexes)} 条",
            f"• 白名单用户：{len(wl_users)} 人 | 白名单用户名：{len(wl_usernames)} 个",
            f"• 累计拦截：删帖 {stats.deleted_count} | 禁言 {stats.muted_count} | 封禁 {stats.banned_count}",
        ]
        await message.reply("\n".join(lines), parse_mode="HTML")

    @router.message(Command("set"))
    async def cmd_set(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/set</code>。", parse_mode="HTML")
            return

        args = (command.args or "").strip().split()
        if len(args) != 2:
            keys_str = ", ".join(DEFAULT_SETTINGS.keys())
            await message.reply(
                "用法：<code>/set &lt;key&gt; &lt;value&gt;</code>\n"
                f"可用配置项：<code>{html.escape(keys_str)}</code>",
                parse_mode="HTML",
            )
            return

        key, raw_val = args[0].lower(), args[1]
        ok, parsed_val, err = validate_setting(key, raw_val)
        if not ok:
            await message.reply(f"❌ {html.escape(err)}", parse_mode="HTML")
            return

        db.set_setting(message.chat.id, key, parsed_val)
        await message.reply(
            f"✅ 已更新 <code>{html.escape(key)}</code> = <code>{html.escape(str(parsed_val))}</code>",
            parse_mode="HTML",
        )

    @router.message(Command("addword"))
    async def cmd_addword(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/addword</code>。", parse_mode="HTML")
            return

        word = (command.args or "").strip()
        if not word:
            await message.reply("用法：<code>/addword &lt;违禁词&gt;</code>", parse_mode="HTML")
            return

        added = db.add_keyword(message.chat.id, word)
        if added:
            await message.reply(
                f"✅ 已添加违禁词：<code>{html.escape(word)}</code>",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                f"ℹ️ 违禁词已存在：<code>{html.escape(word)}</code>",
                parse_mode="HTML",
            )

    @router.message(Command("delword"))
    async def cmd_delword(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/delword</code>。", parse_mode="HTML")
            return

        word = (command.args or "").strip()
        if not word:
            await message.reply("用法：<code>/delword &lt;违禁词&gt;</code>", parse_mode="HTML")
            return

        deleted = db.delete_keyword(message.chat.id, word)
        if deleted:
            await message.reply(
                f"✅ 已删除违禁词：<code>{html.escape(word)}</code>",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                f"⚠️ 未找到违禁词：<code>{html.escape(word)}</code>",
                parse_mode="HTML",
            )

    @router.message(Command("words"))
    async def cmd_words(message: Message, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/words</code>。", parse_mode="HTML")
            return

        words = db.get_keywords(message.chat.id)
        if not words:
            await message.reply("当前群暂无自定义违禁词（内置违禁词库仍生效）。")
            return

        formatted = "\n".join(f"{i}. <code>{html.escape(w)}</code>" for i, w in enumerate(words, 1))
        await message.reply(
            f"<b>自定义违禁词列表（共 {len(words)} 条）</b>\n{formatted}",
            parse_mode="HTML",
        )

    @router.message(Command("addregex"))
    async def cmd_addregex(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/addregex</code>。", parse_mode="HTML")
            return

        pattern = (command.args or "").strip()
        if not pattern:
            await message.reply("用法：<code>/addregex &lt;正则表达式&gt;</code>", parse_mode="HTML")
            return

        try:
            re.compile(pattern)
        except re.error as exc:
            await message.reply(
                f"❌ 正则语法错误：<code>{html.escape(str(exc))}</code>",
                parse_mode="HTML",
            )
            return

        added = db.add_regex(message.chat.id, pattern)
        if added:
            await message.reply(
                f"✅ 已添加正则：<code>{html.escape(pattern)}</code>",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                f"ℹ️ 正则已存在：<code>{html.escape(pattern)}</code>",
                parse_mode="HTML",
            )

    @router.message(Command("delregex"))
    async def cmd_delregex(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/delregex</code>。", parse_mode="HTML")
            return

        pattern = (command.args or "").strip()
        if not pattern:
            await message.reply("用法：<code>/delregex &lt;正则表达式&gt;</code>", parse_mode="HTML")
            return

        deleted = db.delete_regex(message.chat.id, pattern)
        if deleted:
            await message.reply(
                f"✅ 已删除正则：<code>{html.escape(pattern)}</code>",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                f"⚠️ 未找到正则：<code>{html.escape(pattern)}</code>",
                parse_mode="HTML",
            )

    @router.message(Command("regexes"))
    async def cmd_regexes(message: Message, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/regexes</code>。", parse_mode="HTML")
            return

        regexes = db.get_regexes(message.chat.id)
        if not regexes:
            await message.reply("当前群暂无自定义正则（内置正则库仍生效）。")
            return

        formatted = "\n".join(
            f"{i}. <code>{html.escape(p)}</code>" for i, p in enumerate(regexes, 1)
        )
        await message.reply(
            f"<b>自定义正则列表（共 {len(regexes)} 条）</b>\n{formatted}",
            parse_mode="HTML",
        )

    @router.message(Command("whitelist"))
    async def cmd_whitelist(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/whitelist</code>。", parse_mode="HTML")
            return

        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            added = db.add_whitelist_user(message.chat.id, target)
            status = "已加入" if added else "已在"
            await message.reply(
                f"✅ 用户 ID <code>{target}</code> {status}白名单（已清零违规记录）。",
                parse_mode="HTML",
            )
        elif kind == "username" and isinstance(target, str):
            added = db.add_whitelist_username(message.chat.id, target)
            status = "已加入" if added else "已在"
            await message.reply(
                f"✅ 用户名 <code>@{html.escape(target)}</code> {status}白名单。",
                parse_mode="HTML",
            )
        else:
            await message.reply(
                "用法：回复某人消息发送 <code>/whitelist</code>，或 <code>/whitelist user_id|@username</code>",
                parse_mode="HTML",
            )

    @router.message(Command("unwhitelist"))
    async def cmd_unwhitelist(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/unwhitelist</code>。", parse_mode="HTML")
            return

        kind, target = _extract_target_from_command(message, command.args or "")
        if kind == "user_id" and isinstance(target, int):
            removed = db.remove_whitelist_user(message.chat.id, target)
            if removed:
                await message.reply(
                    f"✅ 已将用户 ID <code>{target}</code> 移出白名单。",
                    parse_mode="HTML",
                )
            else:
                await message.reply(
                    f"⚠️ 用户 ID <code>{target}</code> 不在白名单中。",
                    parse_mode="HTML",
                )
        elif kind == "username" and isinstance(target, str):
            removed = db.remove_whitelist_username(message.chat.id, target)
            if removed:
                await message.reply(
                    f"✅ 已将 <code>@{html.escape(target)}</code> 移出白名单。",
                    parse_mode="HTML",
                )
            else:
                await message.reply(
                    f"⚠️ <code>@{html.escape(target)}</code> 不在白名单中。",
                    parse_mode="HTML",
                )
        else:
            await message.reply(
                "用法：回复某人消息发送 <code>/unwhitelist</code>，或 <code>/unwhitelist user_id|@username</code>",
                parse_mode="HTML",
            )

    @router.message(Command("wl"))
    async def cmd_wl(message: Message, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/wl</code>。", parse_mode="HTML")
            return

        wl_users = sorted(db.get_whitelist_users(message.chat.id))
        wl_usernames = sorted(db.get_whitelist_usernames(message.chat.id))

        users_str = ", ".join(f"<code>{uid}</code>" for uid in wl_users) if wl_users else "无"
        names_str = (
            ", ".join(f"<code>@{html.escape(u)}</code>" for u in wl_usernames)
            if wl_usernames
            else "无"
        )
        await message.reply(
            f"<b>当前群白名单</b>\n• 用户 ID（{len(wl_users)}）：{users_str}\n"
            f"• 用户名（{len(wl_usernames)}）：{names_str}",
            parse_mode="HTML",
        )

    @router.message(Command("test"))
    async def cmd_test(message: Message, command: CommandObject, bot: Bot) -> None:
        if not await _is_authorized(message, bot, config, admin_cache):
            return
        if not _is_group(message):
            await message.reply("请在群组内使用 <code>/test &lt;文本&gt;</code>。", parse_mode="HTML")
            return

        sample = (command.args or "").strip()
        if not sample:
            await message.reply("用法：<code>/test &lt;待检测文本&gt;</code>", parse_mode="HTML")
            return

        chat_id = message.chat.id
        settings: dict[str, Any] = db.get_settings(chat_id)
        custom_keywords = db.get_keywords(chat_id)
        custom_regexes = db.get_regexes(chat_id)
        wl_usernames = db.get_whitelist_usernames(chat_id)

        # Preserve any url/text_link/mention entities that fall inside the argument substring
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

        msg_input = MessageInput(
            chat_id=chat_id,
            user_id=0,
            text=sample,
            entities=entities,
        )
        result = detector.check(
            msg_input,
            settings,
            custom_keywords=custom_keywords,
            custom_regexes=custom_regexes,
            whitelist_usernames=wl_usernames,
            dry_run=True,
        )
        if result.blocked:
            detail_line = (
                f"\n• 命中片段：<code>{html.escape(result.detail)}</code>"
                if result.detail
                else ""
            )
            await message.reply(
                f"🚫 <b>会被拦截</b>\n"
                f"• 规则：<code>{html.escape(result.rule)}</code>\n"
                f"• 原因：{html.escape(result.reason)}"
                f"{detail_line}",
                parse_mode="HTML",
            )
        else:
            await message.reply("✅ <b>通过检测</b>（未命中任何拦截规则）", parse_mode="HTML")

    return router
