"""Safe local keyword importer for DaddyKillerBOT (no Telegram chat needed).

Usage examples (in VPS / 1Panel terminal):
    .venv/bin/python import_words.py words.txt
    .venv/bin/python import_words.py words.txt --type delete
    .venv/bin/python import_words.py words.txt --chat-id -1001234567890
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from config import _load_dotenv
from db import Database


def parse_words(raw_text: str) -> list[str]:
    """Parse words from file content (supports newlines, commas, ignores # comments)."""
    words: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for part in re.split(r"[,，]+", stripped):
            item = part.strip()
            if item:
                words.append(item)
    return list(dict.fromkeys(words))


def import_words_file(
    file_path: Path,
    *,
    db_path: Path,
    chat_id: int = 0,
    kind: str = "forbidden",
) -> tuple[int, int]:
    """Import words from `file_path` into SQLite. Returns (added, skipped)."""
    raw = file_path.read_text(encoding="utf-8")
    words = parse_words(raw)
    db = Database(db_path)
    try:
        if kind == "delete":
            added = sum(1 for w in words if db.add_delete_keyword(chat_id, w))
        else:
            added = sum(1 for w in words if db.add_keyword(chat_id, w))
    finally:
        db.close()
    return added, len(words) - added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import forbidden or delete-only keywords directly into DaddyKillerBOT SQLite."
    )
    parser.add_argument(
        "file",
        nargs="?",
        default="words.txt",
        help="Path to keyword text file (default: words.txt)",
    )
    parser.add_argument(
        "--type",
        choices=("forbidden", "delete"),
        default="forbidden",
        help="forbidden = 违禁词(惩罚), delete = 删除词(仅删帖)",
    )
    parser.add_argument(
        "--chat-id",
        type=int,
        default=0,
        help="Target chat_id (default: 0 = global)",
    )
    parser.add_argument(
        "--db",
        default="",
        help="SQLite DB path (defaults to DB_PATH in .env or data/daddykiller.db)",
    )
    args = parser.parse_args(argv)

    _load_dotenv(Path(".env"))
    db_path = Path(
        args.db.strip()
        or os.environ.get("DB_PATH", "data/daddykiller.db").strip()
        or "data/daddykiller.db"
    )
    file_path = Path(args.file)
    if not file_path.is_file():
        print(f"Error: file not found: {file_path}", file=sys.stderr)
        return 1

    added, skipped = import_words_file(
        file_path,
        db_path=db_path,
        chat_id=args.chat_id,
        kind=args.type,
    )
    scope = "global (0)" if args.chat_id == 0 else str(args.chat_id)
    print(
        f"Done: added {added}, skipped {skipped} (scope={scope}, type={args.type}, db={db_path})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
