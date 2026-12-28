import sqlite3
from .table import Table
from ..models import SetRow

SET_COLUMNS = (
    'id, schedule_id, feeling, position, weight, repetitions, time, speed, units, created_at, '
    'level, rpm_min, rpm_max'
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
        level: float = None,
        rpm_min: int = None,
        rpm_max: int = None,
    ) -> None:
        if weight is not None and repetitions is not None:
            is_strength = True
        elif time is not None and (speed is not None or level is not None):
            is_strength = False
        else:
            raise ValueError(
                'Either weight and repetitions, time and speed, or time and resistance must be provided.'
            )
        if level is not None and level <= 0:
            raise ValueError('Resistance must be > 0')
        if rpm_min is not None and rpm_min <= 0:
            raise ValueError('Cadence must be > 0')
        if rpm_min is not None and rpm_max is not None and rpm_max < rpm_min:
            raise ValueError('Cadence range is reversed')

        if feeling is not None and not FEELING_MIN <= feeling <= FEELING_MAX:
            raise ValueError(f"Feeling rating must be from {FEELING_MIN} to {FEELING_MAX}")

        if units is not None:
            if is_strength and units not in ('kg', 'lbs'):
                raise ValueError("Units must be 'kg' or 'lbs' for strength sets")
            if not is_strength and speed is not None and units not in ('kph', 'mph'):
                raise ValueError("Units must be 'kph' or 'mph' for cardio intervals")

        if position < 0:
            raise ValueError('Position must be >= 0')

        if is_strength:
            time = None
            speed = None
            level = None
            rpm_min = None
            rpm_max = None
        else:
            weight = None
            repetitions = None
            if speed is not None:
                level = None
                rpm_min = None
                rpm_max = None
            if rpm_min is not None and rpm_max is None:
                rpm_max = rpm_min

        self.schedule_id = schedule_id
        self.position = position
        self.weight = weight
        self.repetitions = repetitions
        self.time = time
        self.speed = speed
        self.units = units
        self.feeling = feeling
        self.created_at = created_at
        self.level = level
        self.rpm_min = rpm_min
        self.rpm_max = rpm_max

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

    @staticmethod
    def create_sql(table_name: str = 'Workouts', if_not_exists: bool = True) -> str:
        guard = 'IF NOT EXISTS ' if if_not_exists else ''
        return f"""--sql
            CREATE TABLE {guard}{table_name} (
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
                level REAL CHECK(level IS NULL OR level > 0),
                rpm_min INTEGER CHECK(rpm_min IS NULL OR rpm_min > 0),
                rpm_max INTEGER CHECK(rpm_max IS NULL OR rpm_max > 0),
                CHECK(
                    (weight IS NOT NULL AND repetitions IS NOT NULL)
                    OR
                    (time IS NOT NULL AND (speed IS NOT NULL OR level IS NOT NULL))
                ),
                UNIQUE(schedule_id, position),
                FOREIGN KEY (schedule_id) REFERENCES Schedule(id)
            );
        """

    def create(self) -> None:
        self._cursor.execute(self.create_sql())

    def add_set(self, set_record: SetRecord) -> int:
        self._cursor.execute("""--sql
            INSERT INTO Workouts
            (schedule_id, feeling, position, weight, repetitions, time, speed, units, created_at,
             level, rpm_min, rpm_max)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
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
            set_record.level,
            set_record.rpm_min,
            set_record.rpm_max,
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
        level: float = None,
        rpm_min: int = None,
        rpm_max: int = None,
    ) -> None:
        self._cursor.execute("""--sql
            UPDATE Workouts
            SET weight = ?, repetitions = ?, time = ?, speed = ?, units = ?, feeling = ?,
                level = ?, rpm_min = ?, rpm_max = ?
            WHERE id = ?;
        """, (weight, repetitions, time, speed, units, feeling, level, rpm_min, rpm_max, set_id))

    def delete_set(self, set_id: int) -> None:
        self._cursor.execute("DELETE FROM Workouts WHERE id = ?;", (set_id,))

    def delete_workouts_by_schedule(self, schedule_id: int) -> None:
        self._cursor.execute(
            "DELETE FROM Workouts WHERE schedule_id = ?;",
            (schedule_id,),
        )
