import sqlite3
from datetime import date
from .table import Table
from ..models import Session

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

    def get_by_date(self, workout_date: date) -> Session | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE date = ?;",
            (workout_date,),
        )
        row = self._cursor.fetchone()
        return Session._make(row) if row else None

    def get_by_id(self, session_id: int) -> Session | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE id = ?;",
            (session_id,),
        )
        row = self._cursor.fetchone()
        return Session._make(row) if row else None

    def get_open_session(self) -> Session | None:
        self._cursor.execute(
            "SELECT id, date, status FROM Sessions WHERE status = ? ORDER BY date DESC LIMIT 1;",
            (OPEN,),
        )
        row = self._cursor.fetchone()
        return Session._make(row) if row else None

    def get_all_data(self) -> list[Session]:
        self._cursor.execute("SELECT id, date, status FROM Sessions ORDER BY id;")
        return [Session._make(row) for row in self._cursor.fetchall()]

    def set_status(self, session_id: int, status: str) -> None:
        if status not in (OPEN, CLOSED):
            raise ValueError("Session status must be 'open' or 'closed'")
        self._cursor.execute(
            "UPDATE Sessions SET status = ? WHERE id = ?;",
            (status, session_id),
        )

    def set_date(self, session_id: int, workout_date: date) -> None:
        self._cursor.execute(
            "UPDATE Sessions SET date = ? WHERE id = ?;",
            (workout_date, session_id),
        )
