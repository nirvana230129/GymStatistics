import sqlite3
from .table import Table


class ScheduleTable(Table):
    """
    `Schedule` table: exercise order within a session.
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        super().__init__('Schedule', cursor)

    def create(self) -> None:
        self._cursor.execute("""--sql
            CREATE TABLE IF NOT EXISTS Schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                exercise_id INTEGER NOT NULL,
                order_number INTEGER NOT NULL,
                UNIQUE(session_id, exercise_id),
                UNIQUE(session_id, order_number),
                FOREIGN KEY (session_id) REFERENCES Sessions(id),
                FOREIGN KEY (exercise_id) REFERENCES Exercises(id)
            );
        """)

    def add_schedule_record(self, session_id: int, exercise_id: int, order_number: int) -> int:
        self._cursor.execute("""--sql
            INSERT INTO Schedule (session_id, exercise_id, order_number)
            VALUES (?, ?, ?);
        """, (session_id, exercise_id, order_number))
        return self._cursor.lastrowid

    def get_by_session_and_exercise(self, session_id: int, exercise_id: int) -> tuple | None:
        self._cursor.execute("""--sql
            SELECT id, session_id, exercise_id, order_number
            FROM Schedule
            WHERE session_id = ? AND exercise_id = ?;
        """, (session_id, exercise_id))
        return self._cursor.fetchone()

    def get_by_session(self, session_id: int) -> list[tuple]:
        self._cursor.execute("""--sql
            SELECT id, session_id, exercise_id, order_number
            FROM Schedule
            WHERE session_id = ?
            ORDER BY order_number;
        """, (session_id,))
        return self._cursor.fetchall()

    def next_order_number(self, session_id: int) -> int:
        self._cursor.execute(
            "SELECT COALESCE(MAX(order_number), -1) + 1 FROM Schedule WHERE session_id = ?;",
            (session_id,),
        )
        return self._cursor.fetchone()[0]

    def delete_schedule_by_session(self, session_id: int) -> list[int]:
        self._cursor.execute(
            "SELECT id FROM Schedule WHERE session_id = ?;",
            (session_id,),
        )
        deleted_ids = [row[0] for row in self._cursor.fetchall()]
        self._cursor.execute(
            "DELETE FROM Schedule WHERE session_id = ?;",
            (session_id,),
        )
        return deleted_ids

    def delete_schedule_by_exercise(self, exercise_id: int) -> None:
        self._cursor.execute(
            "DELETE FROM Schedule WHERE exercise_id = ?;",
            (exercise_id,),
        )

    def has_column(self, column_name: str) -> bool:
        self._cursor.execute(f"PRAGMA table_info({self.table_name});")
        return any(row[1] == column_name for row in self._cursor.fetchall())
