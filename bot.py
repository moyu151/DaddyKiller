"""Entry point for DaddyKillerBOT (@DaddyKillerBOT)."""

from __future__ import annotations

import asyncio
import html
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllPrivateChats,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from admin_cache import AdminCache
from commands import create_commands_router
from config import load_config
from db import Database
from detector import Detector
from moderation import create_moderation_router
from panel import create_panel_router


def _setup_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )


def _get_git_revision() -> tuple[str, str]:
    """Return (short_sha, commit_subject) of the current repository, or ('', '')."""
    repo_dir = Path(__file__).resolve().parent
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
        subject = subprocess.check_output(
            ["git", "log", "-1", "--pretty=%s"],
            cwd=repo_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
        return sha, subject
    except Exception:
        return "", ""


async def _register_bot_commands(bot: Bot, logger: logging.Logger) -> None:
    """Register Telegram '/' command menus for private chats and group admins."""
    try:
        await bot.set_my_commands(
            commands=[
                BotCommand(command="start", description="打开控制面板与底部快捷栏"),
                BotCommand(command="panel", description="选择/切换管理群组"),
                BotCommand(command="global", description="打开全局设置面板"),
                BotCommand(command="status", description="查看所有群组状态总览"),
                BotCommand(command="help", description="查看使用说明"),
            ],
            scope=BotCommandScopeAllPrivateChats(),
        )
        await bot.set_my_commands(
            commands=[
                BotCommand(command="panel", description="前往私聊设置面板"),
                BotCommand(command="status", description="查看群状态与拦截统计"),
                BotCommand(command="wl", description="快捷加入白名单（支持回复）"),
                BotCommand(command="unwl", description="移出白名单"),
                BotCommand(command="del", description="回复消息快捷删除"),
                BotCommand(command="mute", description="回复消息删帖并禁言"),
                BotCommand(command="pmute", description="回复消息删帖并永久禁言"),
                BotCommand(command="unmute", description="回复消息解除禁言"),
                BotCommand(command="test", description="离线测试拦截规则"),
            ],
            scope=BotCommandScopeAllChatAdministrators(),
        )
    except TelegramAPIError as exc:
        logger.debug("Failed to register bot commands: %s", exc)


async def _notify_admins_on_startup(
    bot: Bot,
    config_super_admins: frozenset[int],
    db: Database,
    logger: logging.Logger,
) -> None:
    """Send a restart/update notification to SUPER_ADMINS, bot admins, and panel admins."""
    recipients = (
        set(config_super_admins)
        | db.get_all_bot_admin_user_ids()
        | db.get_panel_users()
    )
    if not recipients:
        return

    sha, subject = _get_git_revision()
    prev_sha = db.get_meta("last_commit_sha")
    if sha:
        db.set_meta("last_commit_sha", sha)

    is_code_update = bool(sha and prev_sha and sha != prev_sha)
    header = "🚀 <b>代码已更新并重启上线</b>" if is_code_update else "🔄 <b>DaddyKillerBOT 已重启上线</b>"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    group_count = len(db.get_groups())

    lines = [header, ""]
    if sha:
        ver_str = f"<code>{html.escape(prev_sha)}</code> → <code>{html.escape(sha)}</code>" if is_code_update else f"<code>{html.escape(sha)}</code>"
        lines.append(f"• 版本：{ver_str}")
    if subject:
        lines.append(f"• 提交：{html.escape(subject)}")
    lines.append(f"• 时间：<code>{now_str}</code>")
    lines.append(f"• 已托管群组：{group_count} 个")

    text = "\n".join(lines)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚙️ 打开控制面板", callback_data="dk:groups")]
        ]
    )

    for uid in recipients:
        try:
            await bot.send_message(
                chat_id=uid,
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        except TelegramAPIError as exc:
            logger.debug("Failed to send startup notice to %s: %s", uid, exc)


async def main() -> None:
    config = load_config()
    _setup_logging(config.log_level)
    logger = logging.getLogger("daddykiller")

    db = Database(config.db_path)
    detector = Detector()
    admin_cache = AdminCache(ttl_seconds=config.admin_cache_ttl)

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    # Register private UI panel, group shortcuts, then group moderation
    dp.include_router(create_panel_router(config, db, detector, admin_cache))
    dp.include_router(create_commands_router(config, db, detector, admin_cache))
    dp.include_router(create_moderation_router(config, db, detector, admin_cache))

    logger.info(
        "DaddyKillerBOT starting (db=%s, super_admins=%d, notice_delete=%ss, admin_cache_ttl=%ss)",
        config.db_path,
        len(config.super_admins),
        config.notice_delete_seconds,
        config.admin_cache_ttl,
    )

    await _register_bot_commands(bot, logger)
    startup_task = asyncio.create_task(
        _notify_admins_on_startup(bot, config.super_admins, db, logger)
    )

    try:
        await dp.start_polling(
            bot,
            allowed_updates=["message", "edited_message", "callback_query", "my_chat_member"],
            drop_pending_updates=True,
        )
    finally:
        if not startup_task.done():
            startup_task.cancel()
        db.close()
        await bot.session.close()
        logger.info("DaddyKillerBOT stopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
