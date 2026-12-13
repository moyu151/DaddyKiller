"""SQLite (WAL mode) storage layer and per-group configuration for DaddyKillerBOT."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rules import _LEGACY_SEEDED_REGEXES, DEFAULT_GLOBAL_REGEXES, RAW_BUILTIN_KEYWORDS


VALID_ACTIONS: frozenset[str] = frozenset({"delete", "delete_mute", "delete_perm_mute"})

DEFAULT_SETTINGS: dict[str, int | str] = {
    "enabled": 1,
    "block_links": 1,
    "block_mentions": 1,
    "block_forwards": 1,
    "block_sender_chat": 1,
    "block_via_bot": 1,
    "block_photo": 0,
    "block_video": 0,
    "block_document": 1,
    "block_sticker": 0,
    "block_voice": 0,
    "block_contact": 1,
    "check_profile": 1,
    "max_length": 60,
    "max_lines": 3,
    "flood_count": 5,
    "flood_window": 10,
    "repeat_limit": 4,
    "action": "delete_mute",
    "mute_minutes": 1440,
    "mute_after_deletes": 3,
    "perm_mute_after_mutes": 3,
    "delete_delay": 0,
    "notify_delete": 1,
}

BOOL_KEYS: frozenset[str] = frozenset(
    {
        "enabled",
        "block_links",
        "block_mentions",
        "block_forwards",
        "block_sender_chat",
        "block_via_bot",
        "block_photo",
        "block_video",
        "block_document",
        "block_sticker",
        "block_voice",
        "block_contact",
        "check_profile",
        "notify_delete",
    }
)

NON_NEG_INT_KEYS: frozenset[str] = frozenset(
    {
        "max_length",
        "max_lines",
        "flood_count",
        "repeat_limit",
        "mute_after_deletes",
        "perm_mute_after_mutes",
        "delete_delay",
    }
)

POS_INT_KEYS: frozenset[str] = frozenset(
    {
        "flood_window",
        "mute_minutes",
    }
)


def validate_setting(key: str, raw_value: str) -> tuple[bool, int | str, str]:
    """Validate and coerce a setting value.

    Returns (ok, parsed_value, error_message).
    """
    key = key.strip().lower()
    val = raw_value.strip().lower()

    if key not in DEFAULT_SETTINGS:
        return False, "", f"未知配置项 `{key}`。可用项：{', '.join(DEFAULT_SETTINGS.keys())}"

    if key in BOOL_KEYS:
        if val in ("1", "true", "on", "yes"):
            return True, 1, ""
        if val in ("0", "false", "off", "no"):
            return True, 0, ""
        return False, "", f"`{key}` 仅支持 0 或 1（或 on/off）"

    if key in NON_NEG_INT_KEYS:
        try:
            num = int(val)
        except ValueError:
            return False, "", f"`{key}` 必须是非负整数"
        if num < 0:
            return False, "", f"`{key}` 不能小于 0"
        return True, num, ""

    if key in POS_INT_KEYS:
        try:
            num = int(val)
        except ValueError:
            return False, "", f"`{key}` 必须是正整数"
        if num <= 0:
            return False, "", f"`{key}` 必须大于 0"
        return True, num, ""

    if key == "action":
        if val not in VALID_ACTIONS:
            return False, "", f"`action` 仅支持：{' / '.join(sorted(VALID_ACTIONS))}"
        return True, val, ""

    return False, "", f"不支持的配置项 `{key}`"


@dataclass(slots=True)
class GroupStats:
    deleted_count: int = 0
    muted_count: int = 0
    banned_count: int = 0


class Database:
    """Thin synchronous SQLite wrapper with WAL mode enabled."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA synchronous=NORMAL;")
        cur.execute("PRAGMA busy_timeout=5000;")
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS group_settings (
                chat_id INTEGER NOT NULL,
                key     TEXT NOT NULL,
                value   TEXT NOT NULL,
                PRIMARY KEY (chat_id, key)
            );

            CREATE TABLE IF NOT EXISTS keywords (
                chat_id INTEGER NOT NULL,
                word    TEXT NOT NULL,
                PRIMARY KEY (chat_id, word)
            );

            CREATE TABLE IF NOT EXISTS delete_keywords (
                chat_id INTEGER NOT NULL,
                word    TEXT NOT NULL,
                PRIMARY KEY (chat_id, word)
            );

            CREATE TABLE IF NOT EXISTS regex_rules (
                chat_id INTEGER NOT NULL,
                pattern TEXT NOT NULL,
                PRIMARY KEY (chat_id, pattern)
            );

            CREATE TABLE IF NOT EXISTS whitelist_users (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (chat_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS whitelist_usernames (
                chat_id  INTEGER NOT NULL,
                username TEXT NOT NULL,
                PRIMARY KEY (chat_id, username)
            );

            CREATE TABLE IF NOT EXISTS strikes (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                count   INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS mute_strikes (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                count   INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS stats (
                chat_id       INTEGER PRIMARY KEY,
                deleted_count INTEGER NOT NULL DEFAULT 0,
                muted_count   INTEGER NOT NULL DEFAULT 0,
                banned_count  INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS groups (
                chat_id    INTEGER PRIMARY KEY,
                title      TEXT NOT NULL DEFAULT '',
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS panel_users (
                user_id INTEGER PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS bot_meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS bot_admins (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                PRIMARY KEY (chat_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS global_muted_users (
                user_id    INTEGER PRIMARY KEY,
                created_at INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self._conn.commit()
        self._seen_groups: dict[int, str] = {
            int(r["chat_id"]): str(r["title"])
            for r in self._conn.execute("SELECT chat_id, title FROM groups").fetchall()
        }
        self._seed_global_defaults()

    def _seed_global_defaults(self) -> None:
        """Seed built-in keywords into global rules (chat_id=0) once."""
        if self.get_meta("seeded_global_defaults") != "1":
            self._conn.executemany(
                "INSERT OR IGNORE INTO keywords (chat_id, word) VALUES (0, ?)",
                [(w,) for w in RAW_BUILTIN_KEYWORDS],
            )
            if DEFAULT_GLOBAL_REGEXES:
                self._conn.executemany(
                    "INSERT OR IGNORE INTO regex_rules (chat_id, pattern) VALUES (0, ?)",
                    [(p,) for p in DEFAULT_GLOBAL_REGEXES],
                )
            self._conn.execute(
                """
                INSERT INTO bot_meta (key, value) VALUES ('seeded_global_defaults', '1')
                ON CONFLICT(key) DO UPDATE SET value = '1'
                """
            )
            self._conn.commit()

        # One-time cleanup of previously seeded default regexes
        if self.get_meta("cleared_initial_regexes") != "1":
            self._conn.executemany(
                "DELETE FROM regex_rules WHERE chat_id = 0 AND pattern = ?",
                [(p,) for p in _LEGACY_SEEDED_REGEXES],
            )
            self._conn.execute(
                """
                INSERT INTO bot_meta (key, value) VALUES ('cleared_initial_regexes', '1')
                ON CONFLICT(key) DO UPDATE SET value = '1'
                """
            )
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # ── Group Settings ──────────────────────────────────────────────────

    def get_settings(self, chat_id: int) -> dict[str, Any]:
        settings: dict[str, Any] = dict(DEFAULT_SETTINGS)
        rows = []
        if chat_id != 0 and self.is_global_enabled():
            rows.extend(
                self._conn.execute(
                    "SELECT key, value FROM group_settings WHERE chat_id = 0"
                ).fetchall()
            )
        rows.extend(
            self._conn.execute(
                "SELECT key, value FROM group_settings WHERE chat_id = ?",
                (chat_id,),
            ).fetchall()
        )
        for row in rows:
            key = row["key"]
            if key not in DEFAULT_SETTINGS:
                continue
            default_val = DEFAULT_SETTINGS[key]
            if isinstance(default_val, int):
                try:
                    settings[key] = int(row["value"])
                except ValueError:
                    pass
            else:
                settings[key] = str(row["value"])
        return settings

    def set_setting(self, chat_id: int, key: str, value: int | str) -> None:
        self._conn.execute(
            """
            INSERT INTO group_settings (chat_id, key, value)
            VALUES (?, ?, ?)
            ON CONFLICT(chat_id, key) DO UPDATE SET value = excluded.value
            """,
            (chat_id, key, str(value)),
        )
        self._conn.commit()

    # ── Keywords ────────────────────────────────────────────────────────

    def add_keyword(self, chat_id: int, word: str) -> bool:
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO keywords (chat_id, word) VALUES (?, ?)",
            (chat_id, word),
        )
        # If this word exists in delete_keywords, remove it there (keep forbidden keyword only)
        if chat_id == 0:
            self._conn.execute(
                "DELETE FROM delete_keywords WHERE word = ?",
                (word,),
            )
        else:
            self._conn.execute(
                "DELETE FROM delete_keywords WHERE chat_id = ? AND word = ?",
                (chat_id, word),
            )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_keyword(self, chat_id: int, word: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM keywords WHERE chat_id = ? AND word = ?",
            (chat_id, word),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def clear_keywords(self, chat_id: int) -> int:
        cur = self._conn.execute(
            "DELETE FROM keywords WHERE chat_id = ?",
            (chat_id,),
        )
        self._conn.commit()
        return cur.rowcount

    def get_keywords(self, chat_id: int) -> list[str]:
        rows = self._conn.execute(
            "SELECT word FROM keywords WHERE chat_id = ? ORDER BY word",
            (chat_id,),
        ).fetchall()
        return [row["word"] for row in rows]

    def get_effective_keywords(self, chat_id: int) -> list[str]:
        if chat_id == 0 or not self.is_global_enabled():
            return self.get_keywords(chat_id)
        return list(dict.fromkeys(self.get_keywords(0) + self.get_keywords(chat_id)))

    # ── Delete-Only Keywords ────────────────────────────────────────────

    def add_delete_keyword(self, chat_id: int, word: str) -> bool:
        # Never add if already present in forbidden keywords (global or this chat)
        conflict = self._conn.execute(
            "SELECT 1 FROM keywords WHERE word = ? AND chat_id IN (0, ?) LIMIT 1",
            (word, chat_id),
        ).fetchone()
        if conflict is not None:
            return False
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO delete_keywords (chat_id, word) VALUES (?, ?)",
            (chat_id, word),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_delete_keyword(self, chat_id: int, word: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM delete_keywords WHERE chat_id = ? AND word = ?",
            (chat_id, word),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def clear_delete_keywords(self, chat_id: int) -> int:
        cur = self._conn.execute(
            "DELETE FROM delete_keywords WHERE chat_id = ?",
            (chat_id,),
        )
        self._conn.commit()
        return cur.rowcount

    def get_delete_keywords(self, chat_id: int) -> list[str]:
        rows = self._conn.execute(
            "SELECT word FROM delete_keywords WHERE chat_id = ? ORDER BY word",
            (chat_id,),
        ).fetchall()
        return [row["word"] for row in rows]

    def get_effective_delete_keywords(self, chat_id: int) -> list[str]:
        forbidden = set(self.get_effective_keywords(chat_id))
        if chat_id == 0 or not self.is_global_enabled():
            raw = self.get_delete_keywords(chat_id)
        else:
            raw = list(
                dict.fromkeys(
                    self.get_delete_keywords(0) + self.get_delete_keywords(chat_id)
                )
            )
        return [w for w in raw if w not in forbidden]

    # ── Regex Rules ─────────────────────────────────────────────────────

    def add_regex(self, chat_id: int, pattern: str) -> bool:
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO regex_rules (chat_id, pattern) VALUES (?, ?)",
            (chat_id, pattern),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_regex(self, chat_id: int, pattern: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM regex_rules WHERE chat_id = ? AND pattern = ?",
            (chat_id, pattern),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_regexes(self, chat_id: int) -> list[str]:
        rows = self._conn.execute(
            "SELECT pattern FROM regex_rules WHERE chat_id = ? ORDER BY pattern",
            (chat_id,),
        ).fetchall()
        return [row["pattern"] for row in rows]

    def get_effective_regexes(self, chat_id: int) -> list[str]:
        if chat_id == 0 or not self.is_global_enabled():
            return self.get_regexes(chat_id)
        return list(dict.fromkeys(self.get_regexes(0) + self.get_regexes(chat_id)))

    # ── Whitelists ──────────────────────────────────────────────────────

    def add_whitelist_user(self, chat_id: int, user_id: int) -> bool:
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO whitelist_users (chat_id, user_id) VALUES (?, ?)",
            (chat_id, user_id),
        )
        # Clear strikes when whitelisting a user ID
        self._conn.execute(
            "DELETE FROM strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.execute(
            "DELETE FROM mute_strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def remove_whitelist_user(self, chat_id: int, user_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM whitelist_users WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_whitelist_users(self, chat_id: int) -> set[int]:
        rows = self._conn.execute(
            "SELECT user_id FROM whitelist_users WHERE chat_id = ?",
            (chat_id,),
        ).fetchall()
        return {int(row["user_id"]) for row in rows}

    def get_effective_whitelist_users(self, chat_id: int) -> set[int]:
        if chat_id == 0 or not self.is_global_enabled():
            return self.get_whitelist_users(chat_id)
        return self.get_whitelist_users(0) | self.get_whitelist_users(chat_id)

    def add_whitelist_username(self, chat_id: int, username: str) -> bool:
        clean = username.lstrip("@").strip().lower()
        if not clean:
            return False
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO whitelist_usernames (chat_id, username) VALUES (?, ?)",
            (chat_id, clean),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def remove_whitelist_username(self, chat_id: int, username: str) -> bool:
        clean = username.lstrip("@").strip().lower()
        if not clean:
            return False
        cur = self._conn.execute(
            "DELETE FROM whitelist_usernames WHERE chat_id = ? AND username = ?",
            (chat_id, clean),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_whitelist_usernames(self, chat_id: int) -> set[str]:
        rows = self._conn.execute(
            "SELECT username FROM whitelist_usernames WHERE chat_id = ?",
            (chat_id,),
        ).fetchall()
        return {str(row["username"]).lower() for row in rows}

    def get_effective_whitelist_usernames(self, chat_id: int) -> set[str]:
        if chat_id == 0 or not self.is_global_enabled():
            return self.get_whitelist_usernames(chat_id)
        return self.get_whitelist_usernames(0) | self.get_whitelist_usernames(chat_id)

    # ── Strikes ─────────────────────────────────────────────────────────

    def increment_strike(self, chat_id: int, user_id: int) -> int:
        self._conn.execute(
            """
            INSERT INTO strikes (chat_id, user_id, count)
            VALUES (?, ?, 1)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET count = count + 1
            """,
            (chat_id, user_id),
        )
        row = self._conn.execute(
            "SELECT count FROM strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        ).fetchone()
        self._conn.commit()
        return int(row["count"]) if row else 1

    def get_strikes(self, chat_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT count FROM strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        ).fetchone()
        return int(row["count"]) if row else 0

    def reset_strikes(self, chat_id: int, user_id: int) -> None:
        self._conn.execute(
            "DELETE FROM strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.commit()

    def increment_mute_strike(self, chat_id: int, user_id: int) -> int:
        self._conn.execute(
            """
            INSERT INTO mute_strikes (chat_id, user_id, count)
            VALUES (?, ?, 1)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET count = count + 1
            """,
            (chat_id, user_id),
        )
        row = self._conn.execute(
            "SELECT count FROM mute_strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        ).fetchone()
        self._conn.commit()
        return int(row["count"]) if row else 1

    def get_mute_strikes(self, chat_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT count FROM mute_strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        ).fetchone()
        return int(row["count"]) if row else 0

    def reset_mute_strikes(self, chat_id: int, user_id: int) -> None:
        self._conn.execute(
            "DELETE FROM mute_strikes WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.commit()

    # ── Stats ───────────────────────────────────────────────────────────

    def record_stat(
        self,
        chat_id: int,
        *,
        deleted: int = 0,
        muted: int = 0,
        banned: int = 0,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO stats (chat_id, deleted_count, muted_count, banned_count)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                deleted_count = deleted_count + excluded.deleted_count,
                muted_count   = muted_count + excluded.muted_count,
                banned_count  = banned_count + excluded.banned_count
            """,
            (chat_id, deleted, muted, banned),
        )
        self._conn.commit()

    def get_stats(self, chat_id: int) -> GroupStats:
        row = self._conn.execute(
            "SELECT deleted_count, muted_count, banned_count FROM stats WHERE chat_id = ?",
            (chat_id,),
        ).fetchone()
        if not row:
            return GroupStats()
        return GroupStats(
            deleted_count=int(row["deleted_count"]),
            muted_count=int(row["muted_count"]),
            banned_count=int(row["banned_count"]),
        )

    def get_all_stats(self) -> tuple[GroupStats, list[tuple[int, str, GroupStats]]]:
        """Return (totals, per_group_list sorted by total interceptions desc)."""
        totals = GroupStats()
        per_group: list[tuple[int, str, GroupStats]] = []
        rows = self._conn.execute(
            """
            SELECT g.chat_id, g.title,
                   COALESCE(s.deleted_count, 0) AS deleted_count,
                   COALESCE(s.muted_count, 0) AS muted_count,
                   COALESCE(s.banned_count, 0) AS banned_count
            FROM groups g
            LEFT JOIN stats s ON g.chat_id = s.chat_id
            ORDER BY (COALESCE(s.deleted_count, 0) + COALESCE(s.muted_count, 0) + COALESCE(s.banned_count, 0)) DESC,
                     g.updated_at DESC
            """
        ).fetchall()
        for r in rows:
            st = GroupStats(
                deleted_count=int(r["deleted_count"]),
                muted_count=int(r["muted_count"]),
                banned_count=int(r["banned_count"]),
            )
            totals.deleted_count += st.deleted_count
            totals.muted_count += st.muted_count
            totals.banned_count += st.banned_count
            per_group.append((int(r["chat_id"]), str(r["title"]), st))
        return totals, per_group

    # ── Known Groups Registry ───────────────────────────────────────────

    def upsert_group(self, chat_id: int, title: str) -> None:
        clean_title = (title or "").strip() or str(chat_id)
        if self._seen_groups.get(chat_id) == clean_title:
            return
        self._conn.execute(
            """
            INSERT INTO groups (chat_id, title, updated_at)
            VALUES (?, ?, strftime('%s', 'now'))
            ON CONFLICT(chat_id) DO UPDATE SET
                title = excluded.title,
                updated_at = excluded.updated_at
            """,
            (chat_id, clean_title),
        )
        self._conn.commit()
        self._seen_groups[chat_id] = clean_title

    def remove_group(self, chat_id: int) -> None:
        self._conn.execute("DELETE FROM groups WHERE chat_id = ?", (chat_id,))
        self._conn.commit()
        self._seen_groups.pop(chat_id, None)

    def get_groups(self) -> list[tuple[int, str]]:
        rows = self._conn.execute(
            "SELECT chat_id, title FROM groups ORDER BY updated_at DESC"
        ).fetchall()
        return [(int(r["chat_id"]), str(r["title"])) for r in rows]

    def get_group_title(self, chat_id: int) -> str:
        if chat_id == 0:
            return "🌐 全局设置"
        if chat_id in self._seen_groups:
            return self._seen_groups[chat_id]
        row = self._conn.execute(
            "SELECT title FROM groups WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return str(row["title"]) if row else str(chat_id)

    def is_global_enabled(self) -> bool:
        val = self.get_meta("global_enabled")
        return val != "0"

    def set_global_enabled(self, enabled: bool) -> None:
        self.set_meta("global_enabled", "1" if enabled else "0")

    def sync_global_settings_to_all_groups(self) -> int:
        """Clear per-group overrides so all groups inherit global (chat_id=0) settings."""
        self._conn.execute("DELETE FROM group_settings WHERE chat_id != 0")
        self._conn.commit()
        return len(self._seen_groups)

    # ── Panel Users & Bot Meta ──────────────────────────────────────────

    def add_panel_user(self, user_id: int) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO panel_users (user_id) VALUES (?)",
            (user_id,),
        )
        self._conn.commit()

    def get_panel_users(self) -> set[int]:
        rows = self._conn.execute("SELECT user_id FROM panel_users").fetchall()
        return {int(r["user_id"]) for r in rows}

    def get_meta(self, key: str) -> str:
        row = self._conn.execute(
            "SELECT value FROM bot_meta WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row else ""

    def set_meta(self, key: str, value: str) -> None:
        self._conn.execute(
            """
            INSERT INTO bot_meta (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._conn.commit()

    # ── Bot Admins (chat_id=0 for global, chat_id!=0 for per-group) ────

    def add_bot_admin(self, chat_id: int, user_id: int) -> bool:
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO bot_admins (chat_id, user_id) VALUES (?, ?)",
            (chat_id, user_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def remove_bot_admin(self, chat_id: int, user_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM bot_admins WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_bot_admins(self, chat_id: int) -> set[int]:
        rows = self._conn.execute(
            "SELECT user_id FROM bot_admins WHERE chat_id = ?",
            (chat_id,),
        ).fetchall()
        return {int(r["user_id"]) for r in rows}

    def get_all_bot_admin_user_ids(self) -> set[int]:
        rows = self._conn.execute(
            "SELECT DISTINCT user_id FROM bot_admins"
        ).fetchall()
        return {int(r["user_id"]) for r in rows}

    # ── Global Muted Users (cross-group enforcement) ────────────────────

    def add_global_mute(self, user_id: int) -> bool:
        cur = self._conn.execute(
            "INSERT OR IGNORE INTO global_muted_users (user_id, created_at) VALUES (?, strftime('%s', 'now'))",
            (user_id,),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def remove_global_mute(self, user_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM global_muted_users WHERE user_id = ?",
            (user_id,),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def is_global_muted(self, user_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM global_muted_users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return row is not None

    def get_global_muted_users(self) -> list[int]:
        rows = self._conn.execute(
            "SELECT user_id FROM global_muted_users ORDER BY user_id"
        ).fetchall()
        return [int(r["user_id"]) for r in rows]
