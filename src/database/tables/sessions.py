import sqlite3
from datetime import date
from .table import Table

OPEN = 'open'
CLOSED = 'closed'


class SessionsTable(Table):
    """
    `Sessions` table: one workout day with open/closed status.
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        super().__init__('Sessions', cursor)

    def create(self) -> None:
        self._cursor.execute("""--sql
            CREATE TABLE IF NOT EXISTS Sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL UNIQUE,
                status TEXT NOT NULL CHECK(status IN ('open', 'closed'))
            );
        """)

    def add_session(self, workout_date: date, status: str = OPEN) -> int:
        if status not in (OPEN, CLOSED):
            raise ValueError("Session status must be 'open' or 'closed'")
        self._cursor.execute(
            "INSERT INTO Sessions (date, status) VALUES (?, ?);",
            (workout_date, status),
        )
        return self._cursor.lastrowid

    def get_by_date(self, workout_date: date) -> tuple | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE date = ?;",
            (workout_date,),
        )
        return self._cursor.fetchone()

    def get_by_id(self, session_id: int) -> tuple | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE id = ?;",
            (session_id,),
        )
        return self._cursor.fetchone()

    def get_open_session(self) -> tuple | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE status = ? ORDER BY date DESC LIMIT 1;",
            (OPEN,),
        )
        return self._cursor.fetchone()

    def set_status(self, session_id: int, status: str) -> None:
        if status not in (OPEN, CLOSED):
            raise ValueError("Session status must be 'open' or 'closed'")
        self._cursor.execute(
            "UPDATE Sessions SET status = ? WHERE id = ?;",
            (status, session_id),
        )

    def has_column(self, column_name: str) -> bool:
        self._cursor.execute(f"PRAGMA table_info({self.table_name});")
        return any(row[1] == column_name for row in self._cursor.fetchall())
