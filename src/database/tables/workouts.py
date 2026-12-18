import sqlite3
from .table import Table
from ..models import SetRow

SET_COLUMNS = (
    'id, schedule_id, feeling, position, weight, repetitions, time, speed, units, created_at'
)

# Feeling scale: 1 — тяжело, 3 — в самый раз, 5 — легко
FEELING_MIN = 1
FEELING_MAX = 5


class SetRecord:
    """
    One set or cardio interval for a scheduled exercise.
    """

    def __init__(
        self,
        schedule_id: int,
        position: int,
        weight: float = None,
        repetitions: int = None,
        time: int = None,
        speed: float = None,
        units: str = None,
        feeling: int = None,
        created_at: str = None,
    ) -> None:
        if weight is not None and repetitions is not None:
            is_strength = True
        elif time is not None and speed is not None:
            is_strength = False
        else:
            raise ValueError(
                'Either weight and repetitions or time and speed must be provided.'
            )

        if feeling is not None and not FEELING_MIN <= feeling <= FEELING_MAX:
            raise ValueError(f"Feeling rating must be from {FEELING_MIN} to {FEELING_MAX}")

        if units is not None:
            if is_strength and units not in ('kg', 'lbs'):
                raise ValueError("Units must be 'kg' or 'lbs' for strength sets")
            if not is_strength and units not in ('kph', 'mph'):
                raise ValueError("Units must be 'kph' or 'mph' for cardio intervals")

        if position < 0:
            raise ValueError('Position must be >= 0')

        if is_strength:
            time = None
            speed = None
        else:
            weight = None
            repetitions = None

        self.schedule_id = schedule_id
        self.position = position
        self.weight = weight
        self.repetitions = repetitions
        self.time = time
        self.speed = speed
        self.units = units
        self.feeling = feeling
        self.created_at = created_at

    def __str__(self) -> str:
        return (
            '{\n'
            f'\tschedule_id: {self.schedule_id},\n'
            f'\tposition: {self.position},\n'
            f'\tweight: {self.weight},\n'
            f'\trepetitions: {self.repetitions},\n'
            f'\ttime: {self.time},\n'
            f'\tspeed: {self.speed},\n'
            f'\tunits: {self.units},\n'
            f'\tfeeling: {self.feeling}\n'
            '}'
        )


class WorkoutsTable(Table):
    """
    `Workouts` table: one row per set or cardio interval.
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        super().__init__('Workouts', cursor)

    def create(self) -> None:
        self._cursor.execute("""--sql
            CREATE TABLE IF NOT EXISTS Workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_id INTEGER NOT NULL,
                feeling INTEGER CHECK(feeling BETWEEN 1 AND 5),
                position INTEGER NOT NULL CHECK(position >= 0),
                weight REAL,
                repetitions INTEGER CHECK(repetitions > 0),
                time INTEGER CHECK(time > 0),
                speed REAL CHECK(speed > 0),
                units TEXT CHECK(units IN ('kg', 'lbs', 'kph', 'mph') OR units IS NULL),
                created_at TEXT,
                CHECK(
                    (weight IS NOT NULL AND repetitions IS NOT NULL)
                    OR
                    (time IS NOT NULL AND speed IS NOT NULL)
                ),
                UNIQUE(schedule_id, position),
                FOREIGN KEY (schedule_id) REFERENCES Schedule(id)
            );
        """)

    def add_set(self, set_record: SetRecord) -> int:
        self._cursor.execute("""--sql
            INSERT INTO Workouts
            (schedule_id, feeling, position, weight, repetitions, time, speed, units, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            set_record.schedule_id,
            set_record.feeling,
            set_record.position,
            set_record.weight,
            set_record.repetitions,
            set_record.time,
            set_record.speed,
            set_record.units,
            set_record.created_at,
        ))
        return self._cursor.lastrowid

    def get_sets_by_schedule(self, schedule_id: int) -> list[SetRow]:
        self._cursor.execute(f"""--sql
            SELECT {SET_COLUMNS}
            FROM Workouts
            WHERE schedule_id = ?
            ORDER BY position;
        """, (schedule_id,))
        return [SetRow._make(row) for row in self._cursor.fetchall()]

    def get_all_data(self) -> list[SetRow]:
        self._cursor.execute(f"SELECT {SET_COLUMNS} FROM Workouts ORDER BY id;")
        return [SetRow._make(row) for row in self._cursor.fetchall()]

    def get_last_set(self, schedule_id: int) -> SetRow | None:
        self._cursor.execute(f"""--sql
            SELECT {SET_COLUMNS}
            FROM Workouts
            WHERE schedule_id = ?
            ORDER BY position DESC
            LIMIT 1;
        """, (schedule_id,))
        row = self._cursor.fetchone()
        return SetRow._make(row) if row else None

    def count_sets(self, schedule_id: int) -> int:
        self._cursor.execute(
            "SELECT COUNT(*) FROM Workouts WHERE schedule_id = ?;",
            (schedule_id,),
        )
        return self._cursor.fetchone()[0]

    def next_position(self, schedule_id: int) -> int:
        self._cursor.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM Workouts WHERE schedule_id = ?;",
            (schedule_id,),
        )
        return self._cursor.fetchone()[0]

    def get_set(self, set_id: int) -> SetRow | None:
        self._cursor.execute(f"""--sql
            SELECT {SET_COLUMNS}
            FROM Workouts
            WHERE id = ?;
        """, (set_id,))
        row = self._cursor.fetchone()
        return SetRow._make(row) if row else None

    def update_set(
        self,
        set_id: int,
        weight: float = None,
        repetitions: int = None,
        time: int = None,
        speed: float = None,
        units: str = None,
        feeling: int = None,
    ) -> None:
        self._cursor.execute("""--sql
            UPDATE Workouts
            SET weight = ?, repetitions = ?, time = ?, speed = ?, units = ?, feeling = ?
            WHERE id = ?;
        """, (weight, repetitions, time, speed, units, feeling, set_id))

    def delete_set(self, set_id: int) -> None:
        self._cursor.execute("DELETE FROM Workouts WHERE id = ?;", (set_id,))

    def delete_workouts_by_schedule(self, schedule_id: int) -> None:
        self._cursor.execute(
            "DELETE FROM Workouts WHERE schedule_id = ?;",
            (schedule_id,),
        )
