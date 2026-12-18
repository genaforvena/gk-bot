"""Private bot state and the read-only checks used by GK producer timers."""

import argparse
from contextlib import closing
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

DEFAULT_DIR = Path.home() / ".local/state/gk-bot"
USAGE_DAYS = 7
SUGGESTION_DAYS = 30
SUGGESTION_MAX = 800
INBOX_MAX = 200
POLL_MAX_AGE = 900
EVENTS = {
    "entry": ("welcome", "more", "commands"),
    "source": ("voice", "audio", "video", "video_note", "animation", "document", "link"),
    "choice": ("rw", "hs", "tr", "bm", "py", "ls", "lc", "rn", "ag", "au", "analyse",
               "amc_rw", "amc_q", "amc_poly", "amc_lib", "amc_script", "gk_intro", "gk_edit", "gk_chain"),
    "outcome": ("audio", "voice", "video", "ideas", "failed", "queue_full"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS poll (
    id INTEGER PRIMARY KEY CHECK (id = 1), first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    day INTEGER NOT NULL, event TEXT NOT NULL, label TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (day, event, label)
);
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, day INTEGER NOT NULL, text TEXT NOT NULL UNIQUE,
    reviewed INTEGER NOT NULL DEFAULT 0 CHECK (reviewed IN (0, 1))
);
"""


def utc_day(now):
    return int(now) // 86400


def date_label(day):
    return (date(1970, 1, 1) + timedelta(days=day)).isoformat()


class BotData:
    def __init__(self, directory):
        self.path = directory / "feedback.sqlite3"

    def connect(self, readonly=False):
        mode = "ro" if readonly else "rw"
        return sqlite3.connect(f"{self.path.resolve().as_uri()}?mode={mode}", uri=True, timeout=2)

    def initialize(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.executescript(SCHEMA)

    def poll(self, now):
        day = utc_day(now)
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO poll VALUES (1, ?, ?)
                          ON CONFLICT (id) DO UPDATE SET last_seen = excluded.last_seen""", (int(now), int(now)))
            db.execute("DELETE FROM usage WHERE day <= ?", (day - USAGE_DAYS,))
            db.execute("DELETE FROM suggestions WHERE day <= ?", (day - SUGGESTION_DAYS,))

    def count(self, event, label, now):
        if event not in EVENTS or label not in EVENTS[event]:
            print(f"bot data: unknown usage category {event}/{label}", file=sys.stderr, flush=True)
            return
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO usage VALUES (?, ?, ?, 1)
                          ON CONFLICT (day, event, label) DO UPDATE SET count = count + 1""",
                       (utc_day(now), event, label))

    def suggest(self, idea, now):
        day = utc_day(now)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM suggestions WHERE day <= ?", (day - SUGGESTION_DAYS,))
            if db.execute("SELECT 1 FROM suggestions WHERE text = ?", (idea,)).fetchone():
                return "suggest_saved"
            if db.execute("SELECT COUNT(*) FROM suggestions WHERE reviewed = 0").fetchone()[0] >= INBOX_MAX:
                return "suggest_busy"
            db.execute("INSERT INTO suggestions(day, text) VALUES (?, ?)", (day, idea))
        return "suggest_saved"

    def usage(self, now):
        day = utc_day(now)
        with closing(self.connect(readonly=True)) as db:
            db.execute("BEGIN")
            first, last = db.execute("SELECT first_seen, last_seen FROM poll WHERE id = 1").fetchone() or (0, 0)
            if not 0 < first <= last <= now or now - last > POLL_MAX_AGE:
                print("UNKNOWN: no recent successful bot poll recorded")
                return 3
            counts = dict(((event, label), count) for event, label, count in db.execute(
                "SELECT event, label, SUM(count) FROM usage WHERE day BETWEEN ? AND ? GROUP BY event, label",
                (day - USAGE_DAYS + 1, day),
            ))
        print(f"GK bot usage, UTC {date_label(max(utc_day(first), day - USAGE_DAYS + 1))} through {date_label(day)}")
        for event, labels in EVENTS.items():
            print(f"{event}: " + ", ".join(f"{label}={counts.get((event, label), 0)}" for label in labels))
        return 0

    def inbox(self, now, show=False):
        cutoff = utc_day(now) - SUGGESTION_DAYS
        with closing(self.connect(readonly=True)) as db:
            if show:
                for row_id, day, idea in db.execute(
                    "SELECT id, day, text FROM suggestions WHERE reviewed = 0 AND day > ? ORDER BY id", (cutoff,)
                ):
                    print(f"{row_id} {date_label(day)} {json.dumps(idea, ensure_ascii=False)}")
                return 0
            pending = db.execute("SELECT COUNT(*) FROM suggestions WHERE reviewed = 0 AND day > ?",
                                 (cutoff,)).fetchone()[0]
        print(f"{pending} GK bot suggestions pending review.")
        return 2 if pending else 0

    def review(self, row_id):
        with closing(self.connect()) as db, db:
            changed = db.execute("UPDATE suggestions SET reviewed = 1 WHERE id = ? AND reviewed = 0",
                                 (row_id,)).rowcount
        if not changed:
            print("No pending suggestion with that number.", file=sys.stderr)
            return 1
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=Path(os.environ.get("GK_BOT_STATE", DEFAULT_DIR)))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("usage", "feedback", "inbox"):
        commands.add_parser(name)
    commands.add_parser("review").add_argument("number", type=int)
    args = parser.parse_args()
    data = BotData(args.state_dir)
    try:
        if args.command == "usage":
            return data.usage(time.time())
        if args.command == "review":
            return data.review(args.number)
        return data.inbox(time.time(), show=args.command == "inbox")
    except (OSError, sqlite3.Error):
        print("UNKNOWN: bot data is missing or unreadable")
        return 3


if __name__ == "__main__":
    sys.exit(main())
