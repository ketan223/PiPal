"""Persistent conversation history for this PiPal server."""

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

DATABASE = Path(__file__).with_name(".pipal-history.sqlite3")


@contextmanager
def database():
    with closing(sqlite3.connect(DATABASE, timeout=10)) as connection, connection:
        yield connection


def prepare_history():
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY,
                browser_id TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                succeeded INTEGER NOT NULL,
                language TEXT NOT NULL DEFAULT ''
            )
        """)
        if "language" not in {column[1] for column in connection.execute("PRAGMA table_info(turns)")}:
            connection.execute("ALTER TABLE turns ADD COLUMN language TEXT NOT NULL DEFAULT ''")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS turns_by_chat ON turns (browser_id, chat_id, id)"
        )


def save_turn(browser_id, chat_id, turn):
    with database() as connection:
        connection.execute(
            "INSERT INTO turns (browser_id, chat_id, question, answer, succeeded, language) VALUES (?, ?, ?, ?, ?, ?)",
            (browser_id, chat_id, *turn),
        )


def load_turns(browser_id, chat_id):
    with database() as connection:
        return connection.execute(
            "SELECT question, answer, succeeded, language FROM turns WHERE browser_id = ? AND chat_id = ? ORDER BY id",
            (browser_id, chat_id),
        ).fetchall()


def list_chats(browser_id):
    with database() as connection:
        return connection.execute(
            """
            SELECT first.chat_id, first.question
            FROM turns AS first
            JOIN (
                SELECT MIN(id) AS first_id, MAX(id) AS latest_id
                FROM turns
                WHERE browser_id = ?
                GROUP BY chat_id
            ) AS chats ON first.id = chats.first_id
            ORDER BY chats.latest_id DESC
            """,
            (browser_id,),
        ).fetchall()
