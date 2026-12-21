"""Long-term memory: conversation history and facts about the user, in SQLite."""
import sqlite3
from pathlib import Path


class Memory:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL, text TEXT NOT NULL,
                at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL);
            """
        )
        self._db.commit()

    def add_message(self, role: str, text: str) -> None:
        self._db.execute("INSERT INTO messages(role, text) VALUES (?, ?)", (role, text))
        self._db.commit()

    def recent(self, limit: int = 30) -> list[tuple[str, str]]:
        rows = self._db.execute(
            "SELECT role, text FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [tuple(r) for r in reversed(rows)]

    def add_fact(self, text: str) -> None:
        self._db.execute("INSERT INTO facts(text) VALUES (?)", (text.strip(),))
        self._db.commit()

    def forget(self, query: str) -> int:
        cur = self._db.execute(
            "DELETE FROM facts WHERE lower(text) LIKE ?", (f"%{query.lower().strip()}%",)
        )
        self._db.commit()
        return cur.rowcount

    def facts(self) -> list[str]:
        return [r[0] for r in self._db.execute("SELECT text FROM facts ORDER BY id")]

    def clear_conversation(self) -> None:
        self._db.execute("DELETE FROM messages")
        self._db.commit()
