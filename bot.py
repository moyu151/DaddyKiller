"""Entry point for DaddyKillerBOT (@DaddyKillerBOT)."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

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

    try:
        await dp.start_polling(
            bot,
            allowed_updates=["message", "edited_message", "callback_query", "my_chat_member"],
            drop_pending_updates=True,
        )
    finally:
        db.close()
        await bot.session.close()
        logger.info("DaddyKillerBOT stopped.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
