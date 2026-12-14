"""Private-chat interactive Inline Keyboard control panel for DaddyKillerBOT."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from admin_cache import AdminCache
from config import Config
from db import Database, validate_setting
from detector import Detector, EntityInfo, MessageInput

PAGE_SIZE = 8

_BOOL_LABELS: tuple[tuple[str, str], ...] = (
    ("enabled", "总开关"),
    ("block_links", "拦截链接 / t.me"),
    ("block_mentions", "拦截未授权 @提及"),
    ("block_forwards", "拦截转发消息"),
    ("block_sender_chat", "拦截频道马甲"),
    ("block_via_bot", "拦截内联机器人"),
    ("block_photo", "拦截图片 (含动图)"),
    ("block_video", "拦截视频 (含视频消息)"),
    ("block_document", "拦截文档"),
    ("block_sticker", "拦截贴纸"),
    ("block_voice", "拦截语音 / 音频"),
    ("block_contact", "拦截名片"),
    ("check_profile", "检查昵称/用户名"),
    ("notify_delete", "拦截提示自动销毁"),
)

_NUM_META: dict[str, tuple[str, tuple[int, ...], str]] = {
    "max_length": ("最大字数", (0, 30, 60, 100, 150), "字（0=不限）"),
    "max_lines": ("最大行数", (0, 2, 3, 5, 8), "行（0=不限）"),
    "flood_count": ("刷屏条数阈值", (0, 3, 5, 8, 10), "条（0=关闭）"),
    "flood_window": ("刷屏统计窗口", (5, 10, 15, 30, 60), "秒"),
    "repeat_limit": ("反复读 (连续相同)", (0, 2, 3, 4, 5), "条（0=关闭）"),
    "mute_after_deletes": ("被删除几次禁言", (0, 2, 3, 5, 10), "次（0=立即禁言）"),
    "mute_minutes": ("禁言时长", (60, 360, 720, 1440, 4320), "分钟（1440=1天）"),
    "perm_mute_after_mutes": ("被禁言几次永久禁言", (0, 2, 3, 5, 10), "次（0=不永久禁言）"),
    "delete_delay": ("延迟删除消息", (0, 2, 3, 5, 10), "秒（0=立即删除）"),
}

_ACTION_LABELS: dict[str, str] = {
    "delete": "仅删除",
    "delete_mute": "阶梯禁言",
    "delete_perm_mute": "直接永久禁言",
}

_ACTION_ORDER: tuple[str, ...] = ("delete", "delete_mute", "delete_perm_mute")

_BTN_PANEL = "🛡 控制面板"
_BTN_GROUPS = "💬 切换群组"
_BTN_STATUS = "🔄 刷新状态"
_BTN_HELP = "📖 使用说明"

BOTTOM_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=_BTN_PANEL), KeyboardButton(text=_BTN_GROUPS)],
        [KeyboardButton(text=_BTN_STATUS), KeyboardButton(text=_BTN_HELP)],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

_PRIVATE_HELP_TEXT = (
    "<b>📖 DaddyKillerBOT 使用说明</b>\n\n"
    "• <b>私聊机器人</b>：通过下方快捷按钮或内联面板完成所有配置（开关、阈值、惩罚、词库、正则、白名单、管理员、离线测试）。\n"
    "• <b>群内快捷命令</b>（仅管理员名单用户可用）：\n"
    "  <code>/status</code> — 查看群状态与拦截统计\n"
    "  <code>/wl</code> / <code>/unwl</code> — 回复消息或传 <code>@username</code> 快捷白名单\n"
    "  <code>/gkey &lt;词&gt;</code> — 一键添加全局违禁词\n"
    "  <code>/gmute</code> — 回复消息全局永久禁言该用户\n"
    "  <code>/addadmin</code> / <code>/deladmin</code> — 快捷授权/移除群管理员"
)


def _build_overview_status_text(
    db: Database, groups: list[tuple[int, str]]
) -> str:
    if not groups:
        return "<b>📊 群组状态总览</b>\n\n暂未检测到托管群组。"
    total_del = total_mute = total_perm = 0
    lines: list[str] = []
    for chat_id, title in groups[:20]:
        s = db.get_settings(chat_id)
        st = db.get_stats(chat_id)
        total_del += st.deleted_count
        total_mute += st.muted_count
        total_perm += st.banned_count
        icon = "✅" if int(s["enabled"]) else "⏸"
        lines.append(
            f"{icon} <b>{html.escape(title)}</b>\n"
            f"   删帖 {st.deleted_count} · 禁言 {st.muted_count} · 永久禁言 {st.banned_count}"
        )
    header = (
        f"<b>📊 群组状态总览（共 {len(groups)} 个）</b>\n"
        f"汇总：删帖 {total_del} · 禁言 {total_mute} · 永久禁言 {total_perm}\n"
    )
    return header + "\n".join(lines)


def _build_global_stats_view(db: Database) -> tuple[str, InlineKeyboardMarkup]:
    totals, per_group = db.get_all_stats()
    kw_count = len(db.get_keywords(0))
    dk_count = len(db.get_delete_keywords(0))
    re_count = len(db.get_regexes(0))
    wl_count = len(db.get_whitelist_users(0)) + len(db.get_whitelist_usernames(0))
    gmute_count = len(db.get_global_muted_users())

    lines = [
        "<b>📊 全局拦截统计</b>\n",
        f"• 托管群组：<b>{len(per_group)}</b> 个",
        f"• 累计删帖：<b>{totals.deleted_count}</b> 次",
        f"• 累计禁言：<b>{totals.muted_count}</b> 次",
        f"• 累计永久禁言：<b>{totals.banned_count}</b> 次",
        "",
        f"• 全局规则：违禁词 {kw_count} · 删除词 {dk_count} · 正则 {re_count}",
        f"• 全局名单：白名单 {wl_count} · 全局禁言 {gmute_count} 人",
    ]

    if per_group:
        lines.append("\n<b>各群明细（按拦截量排序）：</b>")
        for idx, (_cid, title, st) in enumerate(per_group[:15], 1):
            lines.append(
                f"{idx}. <b>{html.escape(title)}</b> — 删 {st.deleted_count} / 禁 {st.muted_count} / 永久 {st.banned_count}"
            )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 刷新统计", callback_data="dk:gstats"),
                InlineKeyboardButton(text="🔙 返回全局设置", callback_data="dk:global"),
            ]
        ]
    )
    return "\n".join(lines), kb


@dataclass(slots=True)
class PendingInput:
    chat_id: int
    mode: str  # "word" | "regex" | "wl" | "test" | "num:<key>"
    panel_msg_id: int


_cached_bot_username: str | None = None


async def _get_bot_username(bot: Bot) -> str:
    global _cached_bot_username
    if _cached_bot_username is None:
        me = await bot.get_me()
        _cached_bot_username = me.username or ""
    return _cached_bot_username


def _add_to_group_button(bot_username: str) -> InlineKeyboardButton:
    url = (
        f"https://t.me/{bot_username}?startgroup=true&admin=delete_messages+restrict_members"
        if bot_username
        else "https://t.me/"
    )
    return InlineKeyboardButton(text="➕ 拉进群 (预设最小权限)", url=url)


def _is_global_admin(config: Config, db: Database, user_id: int) -> bool:
    return user_id in config.super_admins or user_id in db.get_bot_admins(0)


def _is_any_listed_admin(config: Config, db: Database, user_id: int) -> bool:
    return (
        user_id in config.super_admins
        or user_id in db.get_all_bot_admin_user_ids()
    )


async def _can_manage(
    bot: Bot,
    config: Config,
    db: Database,
    admin_cache: AdminCache,
    chat_id: int,
    user_id: int,
) -> bool:
    if _is_global_admin(config, db, user_id):
        return True
    if chat_id == 0:
        return False
    return user_id in db.get_bot_admins(chat_id)


async def _managed_groups_for_user(
    bot: Bot,
    config: Config,
    db: Database,
    admin_cache: AdminCache,
    user_id: int,
) -> list[tuple[int, str]]:
    all_groups = db.get_groups()
    if _is_global_admin(config, db, user_id):
        return all_groups
    return [
        (chat_id, title)
        for chat_id, title in all_groups
        if user_id in db.get_bot_admins(chat_id)
    ]


def _build_groups_view(
    groups: list[tuple[int, str]],
    *,
    db: Database | None = None,
    is_global: bool = False,
    bot_username: str = "",
) -> tuple[str, InlineKeyboardMarkup]:
    if not groups:
        text = (
            "<b>🤖 DaddyKillerBOT 控制面板</b>\n\n"
            "暂未检测到你管理的群组。\n"
            "点击下方按钮拉机器人进群（已自动预设「删除消息 + 封禁/限制成员」最小权限）："
        )
        rows = [[InlineKeyboardButton(text="🔄 重新检测", callback_data="dk:groups")]]
        if is_global:
            rows.append([_add_to_group_button(bot_username)])
            rows.append(
                [InlineKeyboardButton(text="🌐 全局设置", callback_data="dk:global")]
            )
        return text, InlineKeyboardMarkup(inline_keyboard=rows)

    rows: list[list[InlineKeyboardButton]] = []
    for chat_id, title in groups[:20]:
        if db is not None:
            icon = "✅" if int(db.get_settings(chat_id).get("enabled", 1)) else "⏸"
        else:
            icon = "💬"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{icon} {title[:26]}",
                    callback_data=f"dk:main:{chat_id}",
                )
            ]
        )
    bottom_row = [InlineKeyboardButton(text="🔄 刷新群列表", callback_data="dk:groups")]
    if is_global:
        bottom_row.append(
            InlineKeyboardButton(text="🌐 全局设置", callback_data="dk:global")
        )
    rows.append(bottom_row)
    if is_global:
        rows.append([_add_to_group_button(bot_username)])
    text = (
        "<b>🤖 DaddyKillerBOT 控制面板</b>\n\n"
        f"请选择要管理的群组（共 {len(groups)} 个）："
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_global_view(
    config: Config, db: Database
) -> tuple[str, InlineKeyboardMarkup]:
    g_enabled = db.is_global_enabled()
    s = db.get_settings(0)
    kw_count = len(db.get_keywords(0))
    re_count = len(db.get_regexes(0))
    wl_count = len(db.get_whitelist_users(0)) + len(db.get_whitelist_usernames(0))
    admin_count = len(config.super_admins | db.get_bot_admins(0))
    gmute_count = len(db.get_global_muted_users())
    group_count = len(db.get_groups())

    state_str = "✅ 已生效于所有群" if g_enabled else "⏸ 已暂停（各群独立运行）"
    act_str = _ACTION_LABELS.get(str(s["action"]), str(s["action"]))

    text = (
        "<b>🌐 全局控制面板</b>\n\n"
        f"• 全局规则总闸：{state_str}\n"
        f"  <i>（仅控制全局配置/词库/正则/白名单是否对所有群生效，不影响单群自身开关）</i>\n"
        f"• 全局默认处置：<b>{act_str}</b>（删 {s['mute_after_deletes']} 次禁言 {s['mute_minutes']} 分 / 禁 {s['perm_mute_after_mutes']} 次永久）\n"
        f"• 全局规则：违禁词 {kw_count} · 正则 {re_count} · 白名单 {wl_count} · 全局禁言 {gmute_count} · 管理员 {admin_count}\n"
        f"• 当前托管群组：{group_count} 个"
    )

    tog_label = "⏸ 暂停全局生效" if g_enabled else "▶️ 开启全局生效"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tog_label, callback_data="dk:togg")],
            [
                InlineKeyboardButton(
                    text="🗑 全局默认拦截删除", callback_data="dk:sw:0"
                ),
                InlineKeyboardButton(
                    text="⚙️ 全局默认阈值惩罚", callback_data="dk:lim:0"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"🚫 全局违禁词 ({kw_count})", callback_data="dk:words:0:0"
                ),
                InlineKeyboardButton(
                    text=f"🧩 全局正则 ({re_count})", callback_data="dk:regex:0:0"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"✅ 全局白名单 ({wl_count})", callback_data="dk:wl:0:0"
                ),
                InlineKeyboardButton(
                    text=f"🔇 全局禁言 ({gmute_count})", callback_data="dk:gmutes:0"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"👑 全局管理员 ({admin_count})", callback_data="dk:gadmins:0"
                ),
                InlineKeyboardButton(
                    text="📊 全局统计", callback_data="dk:gstats"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📤 同步默认配置到所有群", callback_data="dk:gsync_ask"
                )
            ],
            [InlineKeyboardButton(text="🔙 返回群列表", callback_data="dk:groups")],
        ]
    )
    return text, kb


def _build_main_view(db: Database, chat_id: int) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    s = db.get_settings(chat_id)
    kw_count = len(db.get_keywords(chat_id))
    re_count = len(db.get_regexes(chat_id))
    wl_count = len(db.get_whitelist_users(chat_id)) + len(db.get_whitelist_usernames(chat_id))
    admin_count = len(db.get_bot_admins(chat_id))
    stats = db.get_stats(chat_id)

    enabled_str = "✅ 运行中" if int(s["enabled"]) else "⏸ 已暂停"
    action_str = _ACTION_LABELS.get(str(s["action"]), str(s["action"]))

    text = (
        f"<b>🛡 {title}</b>\n"
        f"群组 ID：<code>{chat_id}</code>\n\n"
        f"• 状态：{enabled_str}\n"
        f"• 处置方式：<b>{action_str}</b>（删 {s['mute_after_deletes']} 次禁言 {s['mute_minutes']} 分 / 禁 {s['perm_mute_after_mutes']} 次永久）\n"
        f"• 长度/刷屏：≤{s['max_length']} 字 · ≤{s['max_lines']} 行 · {s['flood_count']}条/{s['flood_window']}秒 · 复读 {s['repeat_limit']}条\n"
        f"• 词库/正则/白名单：{kw_count} 词 · {re_count} 正则 · {wl_count} 白名单\n"
        f"• 累计拦截：删帖 {stats.deleted_count} | 禁言 {stats.muted_count} | 封禁 {stats.banned_count}"
    )

    toggle_master_label = "⏸ 暂停拦截" if int(s["enabled"]) else "▶️ 开启拦截"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=toggle_master_label,
                    callback_data=f"dk:togm:{chat_id}",
                ),
                InlineKeyboardButton(
                    text="🗑 拦截删除 (仅删帖)",
                    callback_data=f"dk:sw:{chat_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⚙️ 阈值与惩罚",
                    callback_data=f"dk:lim:{chat_id}",
                ),
                InlineKeyboardButton(
                    text="🧪 离线测试",
                    callback_data=f"dk:ask:{chat_id}:test",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"🚫 违禁词 ({kw_count})",
                    callback_data=f"dk:words:{chat_id}:0",
                ),
                InlineKeyboardButton(
                    text=f"🧩 正则 ({re_count})",
                    callback_data=f"dk:regex:{chat_id}:0",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"✅ 白名单 ({wl_count})",
                    callback_data=f"dk:wl:{chat_id}:0",
                ),
                InlineKeyboardButton(
                    text=f"👮 群管理员 ({admin_count})",
                    callback_data=f"dk:admins:{chat_id}:0",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔄 刷新",
                    callback_data=f"dk:main:{chat_id}",
                ),
                InlineKeyboardButton(
                    text="🔙 切换群组",
                    callback_data="dk:groups",
                ),
            ],
        ]
    )
    return text, kb


def _build_switches_view(db: Database, chat_id: int) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    s = db.get_settings(chat_id)
    rows: list[list[InlineKeyboardButton]] = []
    for key, label in _BOOL_LABELS:
        icon = "✅" if int(s[key]) else "❌"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{icon} {label}",
                    callback_data=f"dk:tog:{chat_id}:{key}",
                )
            ]
        )
    dk_count = len(db.get_delete_keywords(chat_id))
    rows.append(
        [
            InlineKeyboardButton(
                text=f"🗑 删除词管理 ({dk_count} 条，只删不罚)",
                callback_data=f"dk:delwords:{chat_id}:0",
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="🔙 返回主面板", callback_data=f"dk:main:{chat_id}")])
    text = (
        f"<b>🗑 拦截删除设置 — {title}</b>\n"
        "命中以下开关规则<b>仅删除消息</b>，不计入违规也不禁言/封禁（实时生效）："
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_limits_view(db: Database, chat_id: int) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    s = db.get_settings(chat_id)
    act = str(s["action"])
    act_label = _ACTION_LABELS.get(act, act)

    text = (
        f"<b>⚙️ 阈值与惩罚设置 — {title}</b>\n\n"
        f"• 当前处置方式：<b>{act_label}</b>\n"
        f"• 阶梯规则：被删除 <code>{s['mute_after_deletes']}</code> 次禁言 <code>{s['mute_minutes']}</code> 分钟；"
        f"被禁言 <code>{s['perm_mute_after_mutes']}</code> 次永久禁言\n"
        f"• 最大字数：<code>{s['max_length']}</code>（0=不限）\n"
        f"• 最大行数：<code>{s['max_lines']}</code>（0=不限）\n"
        f"• 防刷屏：<code>{s['flood_count']}</code> 条 / <code>{s['flood_window']}</code> 秒\n"
        f"• 反复读：连续 <code>{s['repeat_limit']}</code> 条相同（0=关闭）\n"
        f"• 延迟删帖：<code>{s['delete_delay']}</code> 秒（0=立即删除）"
    )

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=f"🔨 处置方式：{act_label}（点此切换）",
                callback_data=f"dk:act:{chat_id}",
            )
        ],
        [
            InlineKeyboardButton(
                text=f"📏 字数上限 ({s['max_length']})",
                callback_data=f"dk:num:{chat_id}:max_length",
            ),
            InlineKeyboardButton(
                text=f"📐 行数上限 ({s['max_lines']})",
                callback_data=f"dk:num:{chat_id}:max_lines",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"🌊 刷屏条数 ({s['flood_count']})",
                callback_data=f"dk:num:{chat_id}:flood_count",
            ),
            InlineKeyboardButton(
                text=f"⏱ 刷屏窗口 ({s['flood_window']}s)",
                callback_data=f"dk:num:{chat_id}:flood_window",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"🗑 删几次禁言 ({s['mute_after_deletes']}次)",
                callback_data=f"dk:num:{chat_id}:mute_after_deletes",
            ),
            InlineKeyboardButton(
                text=f"🔇 禁言时长 ({s['mute_minutes']}m)",
                callback_data=f"dk:num:{chat_id}:mute_minutes",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"🔒 禁几次永久 ({s['perm_mute_after_mutes']}次)",
                callback_data=f"dk:num:{chat_id}:perm_mute_after_mutes",
            ),
            InlineKeyboardButton(
                text=f"🔁 反复读 ({s['repeat_limit']}条)",
                callback_data=f"dk:num:{chat_id}:repeat_limit",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"⏳ 延迟删帖 ({s['delete_delay']}s)",
                callback_data=f"dk:num:{chat_id}:delete_delay",
            ),
            InlineKeyboardButton(
                text="🔙 返回主面板",
                callback_data=f"dk:main:{chat_id}",
            ),
        ],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_num_editor_view(
    db: Database, chat_id: int, key: str
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    s = db.get_settings(chat_id)
    label, presets, unit = _NUM_META[key]
    current = s[key]

    preset_row = [
        InlineKeyboardButton(
            text=f"{'• ' if current == val else ''}{val}",
            callback_data=f"dk:setv:{chat_id}:{key}:{val}",
        )
        for val in presets
    ]
    rows = [
        preset_row,
        [
            InlineKeyboardButton(
                text="✏️ 自定义输入数值",
                callback_data=f"dk:ask:{chat_id}:num:{key}",
            )
        ],
        [InlineKeyboardButton(text="🔙 返回阈值设置", callback_data=f"dk:lim:{chat_id}")],
    ]
    text = (
        f"<b>⚙️ {label} — {title}</b>\n\n"
        f"当前值：<code>{current}</code> {unit}\n"
        "请选择常用预设，或点击「自定义输入数值」："
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_words_view(
    db: Database, chat_id: int, page: int = 0
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    words = db.get_keywords(chat_id)
    total = len(words)

    if words:
        joined = ", ".join(words)
        if len(joined) > 3400:
            joined = joined[:3400].rsplit(",", 1)[0] + " ...（内容较长已截断显示）"
        body = f"<pre>{html.escape(joined)}</pre>\n<i>点击上方代码块可一键复制；添加时自动去重。</i>"
    else:
        body = "暂无违禁词。"

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="➕ 添加违禁词",
                callback_data=f"dk:ask:{chat_id}:word",
            ),
            InlineKeyboardButton(
                text="🧹 清空违禁词",
                callback_data=f"dk:clrkw_ask:{chat_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🔙 返回主面板",
                callback_data=f"dk:main:{chat_id}",
            )
        ],
    ]
    scope_note = "（全局词库对所有群生效）" if chat_id == 0 else "（全局词库在 🌐 全局设置 中管理）"
    text = f"<b>🚫 违禁词管理 ({total} 条) — {title}</b> {scope_note}\n\n{body}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_delete_words_view(
    db: Database, chat_id: int, page: int = 0
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    words = db.get_delete_keywords(chat_id)
    total = len(words)

    if words:
        joined = ", ".join(words)
        if len(joined) > 3400:
            joined = joined[:3400].rsplit(",", 1)[0] + " ...（内容较长已截断显示）"
        body = (
            f"<pre>{html.escape(joined)}</pre>\n"
            "<i>命中只删除不惩罚；若与违禁词重复，仅保留违禁词。</i>"
        )
    else:
        body = "暂无删除词（命中仅删帖不惩罚；若与违禁词重复会自动保留违禁词）。"

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="➕ 添加删除词",
                callback_data=f"dk:ask:{chat_id}:delword",
            ),
            InlineKeyboardButton(
                text="🧹 清空删除词",
                callback_data=f"dk:clrdk_ask:{chat_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🔙 返回拦截删除",
                callback_data=f"dk:sw:{chat_id}",
            ),
            InlineKeyboardButton(
                text="🏠 主面板",
                callback_data=f"dk:main:{chat_id}",
            ),
        ],
    ]
    scope_note = "（全局删除词对所有群生效）" if chat_id == 0 else "（全局删除词在 🌐 全局设置 中管理）"
    text = f"<b>🗑 删除词管理 ({total} 条) — {title}</b> {scope_note}\n\n{body}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


_REGEX_PAGE_SIZE = 10


def _build_regexes_view(
    db: Database, chat_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    regexes = db.get_regexes(chat_id)
    total = len(regexes)
    max_page = max(0, (total - 1) // _REGEX_PAGE_SIZE)
    page = max(0, min(page, max_page))
    start_idx = page * _REGEX_PAGE_SIZE
    slice_items = regexes[start_idx : start_idx + _REGEX_PAGE_SIZE]

    if slice_items:
        lines = [
            f"{start_idx + i + 1}. <code>{html.escape(pat)}</code>"
            for i, pat in enumerate(slice_items)
        ]
        body = "\n".join(lines)
    else:
        body = "暂无正则规则。"

    rows: list[list[InlineKeyboardButton]] = []
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ 上一页", callback_data=f"dk:regex:{chat_id}:{page - 1}")
        )
    if page < max_page:
        nav_row.append(
            InlineKeyboardButton(text="➡️ 下一页", callback_data=f"dk:regex:{chat_id}:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    action_row = [
        InlineKeyboardButton(
            text="➕ 添加正则",
            callback_data=f"dk:ask:{chat_id}:regex",
        )
    ]
    if regexes:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 删除 (按序号)",
                callback_data=f"dk:ask:{chat_id}:delregex",
            )
        )
    rows.append(action_row)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 返回主面板",
                callback_data=f"dk:main:{chat_id}",
            )
        ]
    )
    scope_note = "（全局正则对所有群生效）" if chat_id == 0 else "（全局正则在 🌐 全局设置 中管理）"
    text = (
        f"<b>🧩 正则管理 ({total} 条) — {title}</b> {scope_note}\n"
        f"第 {page + 1}/{max_page + 1} 页：\n\n{body}"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _whitelist_items(db: Database, chat_id: int) -> list[tuple[str, str]]:
    users = [("uid", str(u)) for u in sorted(db.get_whitelist_users(chat_id))]
    names = [("uname", u) for u in sorted(db.get_whitelist_usernames(chat_id))]
    return names + users


def _build_whitelist_view(
    db: Database, chat_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    items = _whitelist_items(db, chat_id)
    total = len(items)
    max_page = max(0, (total - 1) // PAGE_SIZE)
    page = max(0, min(page, max_page))
    start_idx = page * PAGE_SIZE
    slice_items = items[start_idx : start_idx + PAGE_SIZE]

    if slice_items:
        lines = [
            f"{start_idx + i + 1}. <code>{'@' + html.escape(val) if kind == 'uname' else html.escape(val)}</code>"
            for i, (kind, val) in enumerate(slice_items)
        ]
        body = "\n".join(lines)
    else:
        body = "暂无额外手动白名单。"

    rows: list[list[InlineKeyboardButton]] = []
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ 上一页", callback_data=f"dk:wl:{chat_id}:{page - 1}")
        )
    if page < max_page:
        nav_row.append(
            InlineKeyboardButton(text="➡️ 下一页", callback_data=f"dk:wl:{chat_id}:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    action_row = [
        InlineKeyboardButton(
            text="➕ 添加白名单",
            callback_data=f"dk:ask:{chat_id}:wl",
        )
    ]
    if items:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 删除 (按序号)",
                callback_data=f"dk:ask:{chat_id}:delwl",
            )
        )
    rows.append(action_row)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 返回主面板",
                callback_data=f"dk:main:{chat_id}",
            )
        ]
    )
    scope_note = (
        "全局白名单对所有群生效。"
        if chat_id == 0
        else "已自动包含本群所有 Telegram 管理员。"
    )
    text = (
        f"<b>✅ 白名单管理 ({total} 项) — {title}</b>\n"
        f"{scope_note}（第 {page + 1}/{max_page + 1} 页）：\n\n{body}"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_admins_view(
    db: Database, chat_id: int, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    title = html.escape(db.get_group_title(chat_id))
    admins = sorted(db.get_bot_admins(chat_id))
    total = len(admins)
    max_page = max(0, (total - 1) // PAGE_SIZE)
    page = max(0, min(page, max_page))
    start_idx = page * PAGE_SIZE
    slice_items = admins[start_idx : start_idx + PAGE_SIZE]

    if slice_items:
        body = "\n".join(
            f"{start_idx + i + 1}. <code>{uid}</code>"
            for i, uid in enumerate(slice_items)
        )
    else:
        body = "暂无额外授权的群管理员。"

    rows: list[list[InlineKeyboardButton]] = []
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ 上一页", callback_data=f"dk:admins:{chat_id}:{page - 1}")
        )
    if page < max_page:
        nav_row.append(
            InlineKeyboardButton(text="➡️ 下一页", callback_data=f"dk:admins:{chat_id}:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    action_row = [
        InlineKeyboardButton(
            text="➕ 添加群管理员",
            callback_data=f"dk:ask:{chat_id}:admin",
        )
    ]
    if admins:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 移除 (按序号)",
                callback_data=f"dk:ask:{chat_id}:deladmin",
            )
        )
    rows.append(action_row)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 返回主面板",
                callback_data=f"dk:main:{chat_id}",
            )
        ]
    )
    text = (
        f"<b>👮 群管理员 ({total} 人) — {title}</b>\n"
        f"第 {page + 1}/{max_page + 1} 页：\n\n{body}"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_global_admins_view(
    config: Config, db: Database, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    env_admins = sorted(config.super_admins)
    dyn_admins = sorted(db.get_bot_admins(0))
    total = len(dyn_admins)
    max_page = max(0, (total - 1) // PAGE_SIZE)
    page = max(0, min(page, max_page))
    start_idx = page * PAGE_SIZE
    slice_items = dyn_admins[start_idx : start_idx + PAGE_SIZE]

    if slice_items:
        dyn_body = "\n".join(
            f"{start_idx + i + 1}. <code>{uid}</code>"
            for i, uid in enumerate(slice_items)
        )
    else:
        dyn_body = "暂无动态全局管理员。"

    rows: list[list[InlineKeyboardButton]] = []
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ 上一页", callback_data=f"dk:gadmins:{page - 1}")
        )
    if page < max_page:
        nav_row.append(
            InlineKeyboardButton(text="➡️ 下一页", callback_data=f"dk:gadmins:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    action_row = [
        InlineKeyboardButton(
            text="➕ 添加全局管理员",
            callback_data="dk:ask:0:gadmin",
        )
    ]
    if dyn_admins:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 移除 (按序号)",
                callback_data="dk:ask:0:delgadmin",
            )
        )
    rows.append(action_row)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 返回全局设置",
                callback_data="dk:global",
            )
        ]
    )
    env_str = ", ".join(f"<code>{u}</code>" for u in env_admins) if env_admins else "无"
    text = (
        f"<b>👑 全局管理员管理</b>\n\n"
        f"• <code>.env</code> 超级管理员（只读）：{env_str}\n"
        f"• 动态全局管理员（{total} 人，第 {page + 1}/{max_page + 1} 页）：\n{dyn_body}"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _build_global_mutes_view(
    db: Database, page: int
) -> tuple[str, InlineKeyboardMarkup]:
    users = db.get_global_muted_users()
    total = len(users)
    max_page = max(0, (total - 1) // PAGE_SIZE)
    page = max(0, min(page, max_page))
    start_idx = page * PAGE_SIZE
    slice_items = users[start_idx : start_idx + PAGE_SIZE]

    if slice_items:
        body = "\n".join(
            f"{start_idx + i + 1}. <code>{uid}</code>"
            for i, uid in enumerate(slice_items)
        )
    else:
        body = "暂无全局禁言用户。"

    rows: list[list[InlineKeyboardButton]] = []
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ 上一页", callback_data=f"dk:gmutes:{page - 1}")
        )
    if page < max_page:
        nav_row.append(
            InlineKeyboardButton(text="➡️ 下一页", callback_data=f"dk:gmutes:{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)

    action_row = [
        InlineKeyboardButton(
            text="➕ 添加全局禁言",
            callback_data="dk:ask:0:gmute",
        )
    ]
    if users:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 解除 (按序号)",
                callback_data="dk:ask:0:delgmute",
            )
        )
    rows.append(action_row)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 返回全局设置",
                callback_data="dk:global",
            )
        ]
    )
    text = (
        f"<b>🔇 全局禁言用户 ({total} 人)</b>\n"
        f"加入或发言于任意托管群时自动永久禁言（第 {page + 1}/{max_page + 1} 页）：\n\n{body}"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def _safe_edit(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup,
) -> None:
    msg = callback.message
    if not isinstance(msg, Message):
        return
    try:
        await msg.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
    except TelegramAPIError:
        pass


def create_panel_router(
    config: Config,
    db: Database,
    detector: Detector,
    admin_cache: AdminCache,
) -> Router:
    router = Router(name="private_panel")
    pending_inputs: dict[int, PendingInput] = {}

    @router.message(F.chat.type == "private", Command("start", "panel", "menu", "settings"))
    async def pm_start(message: Message, command: CommandObject, bot: Bot) -> None:
        user = message.from_user
        if user is None:
            return
        pending_inputs.pop(user.id, None)

        if not _is_any_listed_admin(config, db, user.id):
            await message.answer(
                "⛔ 本机器人为私有部署，仅限管理员名单用户使用。",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        arg = (command.args or "").strip()
        if arg.startswith("g_"):
            try:
                target_chat_id = int(arg[2:])
            except ValueError:
                target_chat_id = 0
            if target_chat_id and await _can_manage(
                bot, config, db, admin_cache, target_chat_id, user.id
            ):
                db.add_panel_user(user.id)
                await message.answer(
                    "👋 已打开群组设置面板：",
                    reply_markup=BOTTOM_KEYBOARD,
                )
                text, kb = _build_main_view(db, target_chat_id)
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
                return
            if target_chat_id:
                await message.answer(
                    "❌ 你不是该群管理员，无法管理此群。",
                    reply_markup=BOTTOM_KEYBOARD,
                )
                return

        groups = await _managed_groups_for_user(bot, config, db, admin_cache, user.id)
        is_global = _is_global_admin(config, db, user.id)
        if is_global or groups:
            db.add_panel_user(user.id)
        await message.answer(
            "👋 欢迎使用 <b>DaddyKillerBOT</b>，底部已固定常用快捷按钮：",
            reply_markup=BOTTOM_KEYBOARD,
            parse_mode="HTML",
        )
        if len(groups) == 1 and not is_global:
            text, kb = _build_main_view(db, groups[0][0])
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
            return

        bot_username = await _get_bot_username(bot) if is_global else ""
        text, kb = _build_groups_view(
            groups, db=db, is_global=is_global, bot_username=bot_username
        )
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    @router.message(F.chat.type == "private", Command("global"))
    async def pm_global(message: Message) -> None:
        user = message.from_user
        if user is None:
            return
        pending_inputs.pop(user.id, None)
        if not _is_global_admin(config, db, user.id):
            await message.answer("⛔ 仅全局管理员可打开全局设置。")
            return
        db.add_panel_user(user.id)
        text, kb = _build_global_view(config, db)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    @router.message(F.chat.type == "private", Command("status"))
    async def pm_status(message: Message, bot: Bot) -> None:
        user = message.from_user
        if user is None:
            return
        pending_inputs.pop(user.id, None)
        if not _is_any_listed_admin(config, db, user.id):
            await message.answer(
                "⛔ 本机器人为私有部署，仅限管理员名单用户使用。",
                reply_markup=ReplyKeyboardRemove(),
            )
            return
        groups = await _managed_groups_for_user(bot, config, db, admin_cache, user.id)
        status_text = _build_overview_status_text(db, groups)
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="⚙️ 打开控制面板", callback_data="dk:groups")]
            ]
        )
        await message.answer(status_text, reply_markup=kb, parse_mode="HTML")

    @router.message(F.chat.type == "private", Command("help"))
    async def pm_help(message: Message) -> None:
        user = message.from_user
        if user is None:
            return
        pending_inputs.pop(user.id, None)
        if not _is_any_listed_admin(config, db, user.id):
            await message.answer(
                "⛔ 本机器人为私有部署，仅限管理员名单用户使用。",
                reply_markup=ReplyKeyboardRemove(),
            )
            return
        await message.answer(
            _PRIVATE_HELP_TEXT,
            reply_markup=BOTTOM_KEYBOARD,
            parse_mode="HTML",
        )

    @router.callback_query(F.data.startswith("dk:"))
    async def on_panel_callback(callback: CallbackQuery, bot: Bot) -> None:
        user = callback.from_user
        if not _is_any_listed_admin(config, db, user.id):
            await callback.answer("⛔ 仅限管理员名单用户使用", show_alert=True)
            return
        data = callback.data or ""
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""

        if action == "groups":
            pending_inputs.pop(user.id, None)
            groups = await _managed_groups_for_user(bot, config, db, admin_cache, user.id)
            is_global = _is_global_admin(config, db, user.id)
            bot_username = await _get_bot_username(bot) if is_global else ""
            text, kb = _build_groups_view(
                groups, db=db, is_global=is_global, bot_username=bot_username
            )
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "global":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            pending_inputs.pop(user.id, None)
            text, kb = _build_global_view(config, db)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "gstats":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            text, kb = _build_global_stats_view(db)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "togg":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            new_state = not db.is_global_enabled()
            db.set_global_enabled(new_state)
            text, kb = _build_global_view(config, db)
            await _safe_edit(callback, text, kb)
            await callback.answer("全局规则已生效于所有群" if new_state else "已暂停全局规则")
            return

        if action == "gsync_ask":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            group_count = len(db.get_groups())
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"⚠️ 确认覆盖全部 {group_count} 个群的开关与阈值",
                            callback_data="dk:gsync_do",
                        )
                    ],
                    [InlineKeyboardButton(text="❌ 取消", callback_data="dk:global")],
                ]
            )
            await _safe_edit(
                callback,
                "<b>📤 一键同步确认</b>\n\n"
                f"确定将当前全局默认开关与阈值应用到全部 <b>{group_count}</b> 个群吗？\n"
                "（将清除各群此前单独修改过的开关/阈值覆盖项，词库/正则/白名单不受影响）",
                kb,
            )
            await callback.answer()
            return

        if action == "gsync_do":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            count = db.sync_global_settings_to_all_groups()
            text, kb = _build_global_view(config, db)
            await _safe_edit(callback, text, kb)
            await callback.answer(f"已同步至全部 {count} 个群", show_alert=True)
            return

        if action == "gadmins":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            page = int(parts[2]) if len(parts) >= 3 else 0
            text, kb = _build_global_admins_view(config, db, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "gmutes":
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            page = int(parts[2]) if len(parts) >= 3 else 0
            text, kb = _build_global_mutes_view(db, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if len(parts) < 3:
            await callback.answer()
            return

        try:
            chat_id = int(parts[2])
        except ValueError:
            await callback.answer("无效群组", show_alert=True)
            return

        if not await _can_manage(bot, config, db, admin_cache, chat_id, user.id):
            await callback.answer("❌ 你不是该群管理员", show_alert=True)
            return

        db.add_panel_user(user.id)

        if action == "cancel":
            pending_inputs.pop(user.id, None)
            text, kb = _build_main_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer("已取消")
            return

        if action == "main":
            pending_inputs.pop(user.id, None)
            if chat_id == 0:
                text, kb = _build_global_view(config, db)
            else:
                text, kb = _build_main_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "togm":
            s = db.get_settings(chat_id)
            new_val = 0 if int(s["enabled"]) else 1
            db.set_setting(chat_id, "enabled", new_val)
            text, kb = _build_main_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer("已开启拦截" if new_val else "已暂停拦截")
            return

        if action == "sw":
            text, kb = _build_switches_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "tog" and len(parts) >= 4:
            key = parts[3]
            s = db.get_settings(chat_id)
            if key in s:
                new_val = 0 if int(s[key]) else 1
                db.set_setting(chat_id, key, new_val)
                text, kb = _build_switches_view(db, chat_id)
                await _safe_edit(callback, text, kb)
                await callback.answer("已开启" if new_val else "已关闭")
                return

        if action == "lim":
            text, kb = _build_limits_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "act":
            s = db.get_settings(chat_id)
            cur = str(s["action"])
            idx = _ACTION_ORDER.index(cur) if cur in _ACTION_ORDER else 0
            nxt = _ACTION_ORDER[(idx + 1) % len(_ACTION_ORDER)]
            db.set_setting(chat_id, "action", nxt)
            text, kb = _build_limits_view(db, chat_id)
            await _safe_edit(callback, text, kb)
            await callback.answer(f"已切换为：{_ACTION_LABELS[nxt]}")
            return

        if action == "num" and len(parts) >= 4:
            key = parts[3]
            if key in _NUM_META:
                text, kb = _build_num_editor_view(db, chat_id, key)
                await _safe_edit(callback, text, kb)
                await callback.answer()
                return

        if action == "setv" and len(parts) >= 5:
            key, raw_val = parts[3], parts[4]
            ok, parsed, err = validate_setting(key, raw_val)
            if not ok:
                await callback.answer(err, show_alert=True)
                return
            db.set_setting(chat_id, key, parsed)
            text, kb = _build_num_editor_view(db, chat_id, key)
            await _safe_edit(callback, text, kb)
            await callback.answer(f"已更新为 {parsed}")
            return

        if action == "words":
            page = int(parts[3]) if len(parts) >= 4 else 0
            text, kb = _build_words_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "dw" and len(parts) >= 5:
            idx, page = int(parts[3]), int(parts[4])
            words = db.get_keywords(chat_id)
            abs_idx = page * PAGE_SIZE + idx
            if 0 <= abs_idx < len(words):
                db.delete_keyword(chat_id, words[abs_idx])
                await callback.answer(f"已删除：{words[abs_idx]}")
            else:
                await callback.answer()
            text, kb = _build_words_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            return

        if action == "clrkw_ask":
            total = len(db.get_keywords(chat_id))
            if total == 0:
                await callback.answer("当前没有可清空的违禁词", show_alert=True)
                return
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"⚠️ 确认清空全部 {total} 条违禁词",
                            callback_data=f"dk:clrkw_do:{chat_id}",
                        )
                    ],
                    [InlineKeyboardButton(text="❌ 取消", callback_data=f"dk:words:{chat_id}:0")],
                ]
            )
            await _safe_edit(
                callback,
                f"<b>⚠️ 清空确认 — {html.escape(db.get_group_title(chat_id))}</b>\n\n"
                f"确定要清空全部 <b>{total}</b> 条违禁词吗？此操作不可撤销。",
                kb,
            )
            await callback.answer()
            return

        if action == "clrkw_do":
            removed = db.clear_keywords(chat_id)
            text, kb = _build_words_view(db, chat_id, 0)
            await _safe_edit(callback, text, kb)
            await callback.answer(f"已清空 {removed} 条违禁词", show_alert=True)
            return

        if action == "delwords":
            text, kb = _build_delete_words_view(db, chat_id, 0)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "clrdk_ask":
            total = len(db.get_delete_keywords(chat_id))
            if total == 0:
                await callback.answer("当前没有可清空的删除词", show_alert=True)
                return
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"⚠️ 确认清空全部 {total} 条删除词",
                            callback_data=f"dk:clrdk_do:{chat_id}",
                        )
                    ],
                    [InlineKeyboardButton(text="❌ 取消", callback_data=f"dk:delwords:{chat_id}:0")],
                ]
            )
            await _safe_edit(
                callback,
                f"<b>⚠️ 清空确认 — {html.escape(db.get_group_title(chat_id))}</b>\n\n"
                f"确定要清空全部 <b>{total}</b> 条删除词吗？此操作不可撤销。",
                kb,
            )
            await callback.answer()
            return

        if action == "clrdk_do":
            removed = db.clear_delete_keywords(chat_id)
            text, kb = _build_delete_words_view(db, chat_id, 0)
            await _safe_edit(callback, text, kb)
            await callback.answer(f"已清空 {removed} 条删除词", show_alert=True)
            return

        if action == "regex":
            page = int(parts[3]) if len(parts) >= 4 else 0
            text, kb = _build_regexes_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "dr" and len(parts) >= 5:
            idx, page = int(parts[3]), int(parts[4])
            regexes = db.get_regexes(chat_id)
            abs_idx = page * PAGE_SIZE + idx
            if 0 <= abs_idx < len(regexes):
                db.delete_regex(chat_id, regexes[abs_idx])
                await callback.answer("已删除正则")
            else:
                await callback.answer()
            text, kb = _build_regexes_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            return

        if action == "wl":
            page = int(parts[3]) if len(parts) >= 4 else 0
            text, kb = _build_whitelist_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "du" and len(parts) >= 5:
            idx, page = int(parts[3]), int(parts[4])
            items = _whitelist_items(db, chat_id)
            abs_idx = page * PAGE_SIZE + idx
            if 0 <= abs_idx < len(items):
                kind, val = items[abs_idx]
                if kind == "uid":
                    db.remove_whitelist_user(chat_id, int(val))
                else:
                    db.remove_whitelist_username(chat_id, val)
                await callback.answer("已移出白名单")
            else:
                await callback.answer()
            text, kb = _build_whitelist_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            return

        if action == "admins":
            page = int(parts[3]) if len(parts) >= 4 else 0
            text, kb = _build_admins_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            await callback.answer()
            return

        if action == "da" and len(parts) >= 5:
            idx, page = int(parts[3]), int(parts[4])
            admins = sorted(db.get_bot_admins(chat_id))
            abs_idx = page * PAGE_SIZE + idx
            if 0 <= abs_idx < len(admins):
                db.remove_bot_admin(chat_id, admins[abs_idx])
                await callback.answer(f"已移除管理员 {admins[abs_idx]}")
            else:
                await callback.answer()
            text, kb = _build_admins_view(db, chat_id, page)
            await _safe_edit(callback, text, kb)
            return

        if action == "dga" and len(parts) >= 5:
            if not _is_global_admin(config, db, user.id):
                await callback.answer("❌ 仅全局管理员可操作", show_alert=True)
                return
            idx, page = int(parts[3]), int(parts[4])
            admins = sorted(db.get_bot_admins(0))
            abs_idx = page * PAGE_SIZE + idx
            if 0 <= abs_idx < len(admins):
                db.remove_bot_admin(0, admins[abs_idx])
                await callback.answer(f"已移除全局管理员 {admins[abs_idx]}")
            else:
                await callback.answer()
            text, kb = _build_global_admins_view(config, db, page)
            await _safe_edit(callback, text, kb)
            return

        if action == "ask" and len(parts) >= 4:
            mode = ":".join(parts[3:])
            msg_id = callback.message.message_id if isinstance(callback.message, Message) else 0
            pending_inputs[user.id] = PendingInput(
                chat_id=chat_id, mode=mode, panel_msg_id=msg_id
            )
            title = html.escape(db.get_group_title(chat_id))
            prompts = {
                "word": (
                    f"<b>➕ 添加违禁词 — {title}</b>\n\n"
                    "请发送要添加的违禁词（支持换行、逗号或空格批量添加，自动去重）："
                ),
                "delword": (
                    f"<b>➕ 添加删除词（仅删帖不惩罚）— {title}</b>\n\n"
                    "请发送要添加的删除词（支持换行、逗号或空格批量添加；若与违禁词重复将自动跳过）："
                ),
                "regex": f"<b>➕ 添加正则 — {title}</b>\n\n请直接发送一条 Python 正则表达式：",
                "delregex": (
                    f"<b>🗑 按序号删除正则 — {title}</b>\n\n"
                    "请发送要删除的正则序号（支持多个，用空格或逗号分隔，如 <code>1 3</code>）："
                ),
                "wl": (
                    f"<b>➕ 添加白名单 — {title}</b>\n\n"
                    "请发送 <code>@username</code>、用户数字 ID，或直接转发该用户的消息："
                ),
                "delwl": (
                    f"<b>🗑 按序号移出白名单 — {title}</b>\n\n"
                    "请发送要移出的白名单序号（支持多个，用空格或逗号分隔，如 <code>1 3</code>）："
                ),
                "admin": (
                    f"<b>➕ 添加群管理员 — {title}</b>\n\n"
                    "请发送目标用户的<b>数字 ID</b>，或直接<b>转发该用户的消息</b>："
                ),
                "deladmin": (
                    f"<b>🗑 按序号移除群管理员 — {title}</b>\n\n"
                    "请发送要移除的管理员序号（支持多个，用空格或逗号分隔，如 <code>1 2</code>）："
                ),
                "gadmin": (
                    "<b>➕ 添加全局管理员</b>\n\n"
                    "请发送目标用户的<b>数字 ID</b>，或直接<b>转发该用户的消息</b>："
                ),
                "delgadmin": (
                    "<b>🗑 按序号移除全局管理员</b>\n\n"
                    "请发送要移除的全局管理员序号（支持多个，用空格或逗号分隔）："
                ),
                "gmute": (
                    "<b>🔇 添加全局禁言用户</b>\n\n"
                    "请发送目标用户的<b>数字 ID</b>，或直接<b>转发该用户的消息</b>："
                ),
                "delgmute": (
                    "<b>🗑 按序号解除全局禁言</b>\n\n"
                    "请发送要从全局禁言名单移除的序号（支持多个，用空格或逗号分隔）："
                ),
                "test": (
                    f"<b>🧪 离线模拟测试 — {title}</b>\n\n"
                    "请直接发送待检测文本（可连续发送多条测试，不会计入防刷屏）："
                ),
            }
            if mode.startswith("num:"):
                key = mode.split(":", 1)[1]
                label = _NUM_META.get(key, (key,))[0]
                prompt_text = f"<b>✏️ 自定义 {label} — {title}</b>\n\n请直接发送一个整数："
                back_cb = f"dk:num:{chat_id}:{key}"
            elif mode in ("gadmin", "delgadmin"):
                prompt_text = prompts[mode]
                back_cb = "dk:gadmins:0"
            elif mode in ("gmute", "delgmute"):
                prompt_text = prompts[mode]
                back_cb = "dk:gmutes:0"
            elif mode in ("admin", "deladmin"):
                prompt_text = prompts[mode]
                back_cb = f"dk:admins:{chat_id}:0"
            elif mode == "word":
                prompt_text = prompts["word"]
                back_cb = f"dk:words:{chat_id}:0"
            elif mode == "delword":
                prompt_text = prompts["delword"]
                back_cb = f"dk:delwords:{chat_id}:0"
            elif mode in ("regex", "delregex"):
                prompt_text = prompts[mode]
                back_cb = f"dk:regex:{chat_id}:0"
            elif mode in ("wl", "delwl"):
                prompt_text = prompts[mode]
                back_cb = f"dk:wl:{chat_id}:0"
            else:
                prompt_text = prompts.get(mode, "请输入内容：")
                back_cb = f"dk:main:{chat_id}"

            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="❌ 取消并返回", callback_data=back_cb)]
                ]
            )
            await _safe_edit(callback, prompt_text, kb)
            await callback.answer()
            return

        await callback.answer()

    @router.message(F.chat.type == "private")
    async def pm_text_input(message: Message, bot: Bot) -> None:
        user = message.from_user
        if user is None:
            return
        if not _is_any_listed_admin(config, db, user.id):
            pending_inputs.pop(user.id, None)
            await message.answer(
                "⛔ 本机器人为私有部署，仅限管理员名单用户使用。",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        raw_btn = (message.text or "").strip()
        if raw_btn in (_BTN_PANEL, _BTN_GROUPS, _BTN_STATUS, _BTN_HELP):
            pending_inputs.pop(user.id, None)
            groups = await _managed_groups_for_user(bot, config, db, admin_cache, user.id)
            is_global = _is_global_admin(config, db, user.id)
            if is_global or groups:
                db.add_panel_user(user.id)

            if raw_btn == _BTN_HELP:
                await message.answer(
                    _PRIVATE_HELP_TEXT,
                    reply_markup=BOTTOM_KEYBOARD,
                    parse_mode="HTML",
                )
                return

            if raw_btn == _BTN_STATUS:
                status_text = _build_overview_status_text(db, groups)
                kb = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="⚙️ 打开控制面板", callback_data="dk:groups")]
                    ]
                )
                await message.answer(status_text, reply_markup=kb, parse_mode="HTML")
                return

            if raw_btn == _BTN_PANEL and len(groups) == 1 and not is_global:
                text, kb = _build_main_view(db, groups[0][0])
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
                return

            bot_username = await _get_bot_username(bot) if is_global else ""
            text, kb = _build_groups_view(
                groups, db=db, is_global=is_global, bot_username=bot_username
            )
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
            return

        pending = pending_inputs.get(user.id)
        if pending is None:
            groups = await _managed_groups_for_user(bot, config, db, admin_cache, user.id)
            is_global = _is_global_admin(config, db, user.id)
            bot_username = await _get_bot_username(bot) if is_global else ""
            text, kb = _build_groups_view(
                groups, db=db, is_global=is_global, bot_username=bot_username
            )
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
            return

        chat_id = pending.chat_id
        if not await _can_manage(bot, config, db, admin_cache, chat_id, user.id):
            pending_inputs.pop(user.id, None)
            await message.answer("❌ 你已不再是该群管理员。")
            return

        mode = pending.mode
        raw = (message.text or message.caption or "").strip()

        if mode == "test":
            if not raw:
                await message.answer("请发送文本消息进行测试。")
                return
            entities: list[EntityInfo] = []
            if message.text and message.entities:
                for ent in message.entities:
                    if ent.type in ("url", "text_link", "mention"):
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
                MessageInput(chat_id=chat_id, user_id=0, text=raw, entities=entities),
                db.get_settings(chat_id),
                custom_keywords=db.get_effective_keywords(chat_id),
                delete_keywords=db.get_effective_delete_keywords(chat_id),
                custom_regexes=db.get_effective_regexes(chat_id),
                whitelist_usernames=wl_usernames,
                dry_run=True,
            )
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔙 返回主面板",
                            callback_data=f"dk:main:{chat_id}",
                        )
                    ]
                ]
            )
            if result.blocked:
                await message.answer(
                    f"🚫 <b>会被拦截</b>\n"
                    f"• 规则：<code>{html.escape(result.rule)}</code>\n"
                    f"• 原因：{html.escape(result.reason)}\n\n"
                    "可继续发送下一条文本测试，或点击返回：",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            else:
                await message.answer(
                    "✅ <b>通过检测</b>（未命中任何拦截规则）\n\n可继续发送下一条文本测试，或点击返回：",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            return

        if mode == "word":
            words = [w.strip() for w in re.split(r"[\s,，]+", raw) if w.strip()]
            if not words:
                await message.answer("请输入有效违禁词。")
                return
            unique_words = list(dict.fromkeys(words))
            added = sum(1 for w in unique_words if db.add_keyword(chat_id, w))
            skipped = len(unique_words) - added
            pending_inputs.pop(user.id, None)
            text, kb = _build_words_view(db, chat_id, 0)
            await message.answer(
                f"✅ 新增 {added} 条违禁词（去重跳过 {skipped} 条）。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode == "delword":
            words = [w.strip() for w in re.split(r"[\s,，]+", raw) if w.strip()]
            if not words:
                await message.answer("请输入有效删除词。")
                return
            unique_words = list(dict.fromkeys(words))
            added = sum(1 for w in unique_words if db.add_delete_keyword(chat_id, w))
            skipped = len(unique_words) - added
            pending_inputs.pop(user.id, None)
            text, kb = _build_delete_words_view(db, chat_id, 0)
            await message.answer(
                f"✅ 新增 {added} 条删除词（跳过 {skipped} 条重复或已存在于违禁词）。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode == "delregex":
            tokens = [t for t in re.split(r"[\s,，]+", raw) if t]
            indices: list[int] = []
            for tok in tokens:
                if tok.isdigit() and int(tok) >= 1:
                    indices.append(int(tok))
            if not indices:
                await message.answer("❌ 请输入有效的正整数序号（例如 <code>1</code> 或 <code>1 3</code>）：", parse_mode="HTML")
                return
            regexes = db.get_regexes(chat_id)
            deleted_count = 0
            for idx in dict.fromkeys(indices):
                if 1 <= idx <= len(regexes):
                    if db.delete_regex(chat_id, regexes[idx - 1]):
                        deleted_count += 1
            pending_inputs.pop(user.id, None)
            text, kb = _build_regexes_view(db, chat_id, 0)
            await message.answer(
                f"✅ 已删除 {deleted_count} 条正则。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode == "regex":
            if not raw:
                await message.answer("请输入正则表达式。")
                return
            try:
                re.compile(raw)
            except re.error as exc:
                await message.answer(
                    f"❌ 正则语法错误：<code>{html.escape(str(exc))}</code>\n请重新发送：",
                    parse_mode="HTML",
                )
                return
            db.add_regex(chat_id, raw)
            pending_inputs.pop(user.id, None)
            text, kb = _build_regexes_view(db, chat_id, 0)
            await message.answer(
                f"✅ 已添加正则 <code>{html.escape(raw)}</code>。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode == "gmute":
            if not _is_global_admin(config, db, user.id):
                pending_inputs.pop(user.id, None)
                await message.answer("❌ 仅全局管理员可操作。")
                return
            target_uid: int | None = None
            fwd = message.forward_origin
            if fwd and getattr(fwd, "sender_user", None):
                target_uid = fwd.sender_user.id
            elif raw.isdigit():
                target_uid = int(raw)
            if target_uid is None:
                await message.answer(
                    "❌ 未识别到用户 ID，请发送数字 ID 或直接转发该用户的消息：",
                    parse_mode="HTML",
                )
                return
            db.add_global_mute(target_uid)
            pending_inputs.pop(user.id, None)
            text, kb = _build_global_mutes_view(db, 0)
            await message.answer(
                f"🔇 已将 <code>{target_uid}</code> 加入全局禁言名单。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode in ("delwl", "deladmin", "delgadmin", "delgmute"):
            tokens = [t for t in re.split(r"[\s,，]+", raw) if t]
            indices = [int(t) for t in tokens if t.isdigit() and int(t) >= 1]
            if not indices:
                await message.answer(
                    "❌ 请输入有效的正整数序号（例如 <code>1</code> 或 <code>1 3</code>）：",
                    parse_mode="HTML",
                )
                return
            removed = 0
            if mode == "delwl":
                items = _whitelist_items(db, chat_id)
                for idx in dict.fromkeys(indices):
                    if 1 <= idx <= len(items):
                        kind, val = items[idx - 1]
                        ok = (
                            db.remove_whitelist_user(chat_id, int(val))
                            if kind == "uid"
                            else db.remove_whitelist_username(chat_id, val)
                        )
                        if ok:
                            removed += 1
                pending_inputs.pop(user.id, None)
                text, kb = _build_whitelist_view(db, chat_id, 0)
                await message.answer(
                    f"✅ 已移出 {removed} 项白名单。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            elif mode == "deladmin":
                admins = sorted(db.get_bot_admins(chat_id))
                for idx in dict.fromkeys(indices):
                    if 1 <= idx <= len(admins) and db.remove_bot_admin(chat_id, admins[idx - 1]):
                        removed += 1
                pending_inputs.pop(user.id, None)
                text, kb = _build_admins_view(db, chat_id, 0)
                await message.answer(
                    f"✅ 已移除 {removed} 位群管理员。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            elif mode == "delgmute":
                if not _is_global_admin(config, db, user.id):
                    pending_inputs.pop(user.id, None)
                    await message.answer("❌ 仅全局管理员可操作。")
                    return
                users = db.get_global_muted_users()
                for idx in dict.fromkeys(indices):
                    if 1 <= idx <= len(users) and db.remove_global_mute(users[idx - 1]):
                        removed += 1
                pending_inputs.pop(user.id, None)
                text, kb = _build_global_mutes_view(db, 0)
                await message.answer(
                    f"✅ 已从全局禁言名单移除 {removed} 人。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            else:
                if not _is_global_admin(config, db, user.id):
                    pending_inputs.pop(user.id, None)
                    await message.answer("❌ 仅全局管理员可操作。")
                    return
                admins = sorted(db.get_bot_admins(0))
                for idx in dict.fromkeys(indices):
                    if 1 <= idx <= len(admins) and db.remove_bot_admin(0, admins[idx - 1]):
                        removed += 1
                pending_inputs.pop(user.id, None)
                text, kb = _build_global_admins_view(config, db, 0)
                await message.answer(
                    f"✅ 已移除 {removed} 位全局管理员。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            return

        if mode == "wl":
            added_msg = ""
            fwd = message.forward_origin
            if fwd and getattr(fwd, "sender_user", None):
                uid = fwd.sender_user.id
                db.add_whitelist_user(chat_id, uid)
                added_msg = f"✅ 已将用户 ID <code>{uid}</code> 加入白名单。"
            elif raw.isdigit():
                uid = int(raw)
                db.add_whitelist_user(chat_id, uid)
                added_msg = f"✅ 已将用户 ID <code>{uid}</code> 加入白名单。"
            elif raw.startswith("@") or re.fullmatch(r"[a-zA-Z0-9_]{3,32}", raw):
                uname = raw.lstrip("@").lower()
                db.add_whitelist_username(chat_id, uname)
                added_msg = f"✅ 已将 <code>@{html.escape(uname)}</code> 加入白名单。"
            else:
                await message.answer(
                    "❌ 未识别，请发送 <code>@username</code>、数字 ID，或转发对方消息：",
                    parse_mode="HTML",
                )
                return

            pending_inputs.pop(user.id, None)
            text, kb = _build_whitelist_view(db, chat_id, 0)
            await message.answer(
                f"{added_msg}\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )
            return

        if mode in ("admin", "gadmin"):
            target_uid: int | None = None
            fwd = message.forward_origin
            if fwd and getattr(fwd, "sender_user", None):
                target_uid = fwd.sender_user.id
            elif raw.isdigit():
                target_uid = int(raw)

            if target_uid is None:
                await message.answer(
                    "❌ 未识别到用户 ID，请发送数字 ID 或直接转发该用户的消息：",
                    parse_mode="HTML",
                )
                return

            target_chat = 0 if mode == "gadmin" else chat_id
            db.add_bot_admin(target_chat, target_uid)
            db.add_panel_user(target_uid)
            pending_inputs.pop(user.id, None)

            if mode == "gadmin":
                text, kb = _build_global_admins_view(config, db, 0)
                await message.answer(
                    f"✅ 已添加全局管理员 <code>{target_uid}</code>。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            else:
                text, kb = _build_admins_view(db, chat_id, 0)
                await message.answer(
                    f"✅ 已添加群管理员 <code>{target_uid}</code>。\n\n{text}",
                    reply_markup=kb,
                    parse_mode="HTML",
                )
            return

        if mode.startswith("num:"):
            key = mode.split(":", 1)[1]
            ok, parsed, err = validate_setting(key, raw)
            if not ok:
                await message.answer(f"❌ {html.escape(err)}\n请重新输入：", parse_mode="HTML")
                return
            db.set_setting(chat_id, key, parsed)
            pending_inputs.pop(user.id, None)
            text, kb = _build_num_editor_view(db, chat_id, key)
            await message.answer(
                f"✅ 已更新 <code>{html.escape(key)}</code> = <code>{parsed}</code>。\n\n{text}",
                reply_markup=kb,
                parse_mode="HTML",
            )

    return router
