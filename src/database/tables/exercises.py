import sqlite3
from .table import Table

STRENGTH = 'strength'
CARDIO = 'cardio'
NORMAL = 'normal'
ASSISTED = 'assisted'
DEFAULT_WEIGHT_STEP = 2.5


class ExercisesTable(Table):
    """
    `Exercises` table: exercises and their attributes.
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        super().__init__('Exercises', cursor)

    def create(self) -> None:
        self._cursor.execute("""--sql
            CREATE TABLE IF NOT EXISTS Exercises (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                alias TEXT UNIQUE,
                target_muscle_group TEXT,
                type TEXT NOT NULL CHECK(type IN ('strength', 'cardio')),
                weight_type TEXT CHECK(weight_type IN ('normal', 'assisted') OR weight_type IS NULL),
                machine_settings TEXT,
                weight_step REAL CHECK(weight_step IS NULL OR weight_step > 0),
                CHECK(
                    (type = 'strength' AND weight_type IN ('normal', 'assisted'))
                    OR
                    (type = 'cardio' AND weight_type IS NULL)
                )
            );
        """)

    def add_exercise(
        self,
        exercise_name: str,
        alias: str = None,
        target_muscle_group: str = None,
        exercise_type: str = STRENGTH,
        weight_type: str = NORMAL,
        machine_settings: str = None,
        weight_step: float = None,
        exercise_id: int = None,
    ) -> int:
        if exercise_type not in (STRENGTH, CARDIO):
            raise ValueError("Exercise type must be 'strength' or 'cardio'")
        if exercise_type == CARDIO:
            weight_type = None
            weight_step = None
        else:
            if weight_type not in (NORMAL, ASSISTED):
                raise ValueError("Weight type must be 'normal' or 'assisted' for strength exercises")
            if weight_step is None:
                weight_step = DEFAULT_WEIGHT_STEP
            if weight_step <= 0:
                raise ValueError('Weight step must be > 0')

        if alias == '':
            alias = None
        if target_muscle_group == '':
            target_muscle_group = None
        if machine_settings == '':
            machine_settings = None

        columns = (
            'name, alias, target_muscle_group, type, weight_type, machine_settings, weight_step'
        )
        values = (
            exercise_name,
            alias,
            target_muscle_group,
            exercise_type,
            weight_type,
            machine_settings,
            weight_step,
        )

        if exercise_id is None:
            self._cursor.execute(
                f"INSERT INTO Exercises ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?);",
                values,
            )
        else:
            self._cursor.execute(
                f"INSERT INTO Exercises (id, {columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                (exercise_id, *values),
            )
        return self._cursor.lastrowid

    def get_exercise_id(self, exercise_name: str, may_be_alias: bool = False) -> int | None:
        if may_be_alias:
            self._cursor.execute(
                "SELECT id FROM Exercises WHERE name = ? OR alias = ?;",
                (exercise_name, exercise_name),
            )
        else:
            self._cursor.execute(
                "SELECT id FROM Exercises WHERE name = ?;",
                (exercise_name,),
            )
        data = self._cursor.fetchone()
        return data[0] if data else None

    def get_exercise(self, exercise_name: str, may_be_alias: bool = False) -> tuple | None:
        columns = (
            'id, name, alias, target_muscle_group, type, weight_type, '
            'machine_settings, weight_step'
        )
        if may_be_alias:
            self._cursor.execute(
                f"SELECT {columns} FROM Exercises WHERE name = ? OR alias = ?;",
                (exercise_name, exercise_name),
            )
        else:
            self._cursor.execute(
                f"SELECT {columns} FROM Exercises WHERE name = ?;",
                (exercise_name,),
            )
        return self._cursor.fetchone()

    def get_exercise_by_id(self, exercise_id: int) -> tuple | None:
        self._cursor.execute(
            """SELECT id, name, alias, target_muscle_group, type, weight_type,
                      machine_settings, weight_step
               FROM Exercises WHERE id = ?;""",
            (exercise_id,),
        )
        return self._cursor.fetchone()

    def update_machine_settings(self, exercise_id: int, machine_settings: str | None) -> None:
        if machine_settings == '':
            machine_settings = None
        self._cursor.execute(
            "UPDATE Exercises SET machine_settings = ? WHERE id = ?;",
            (machine_settings, exercise_id),
        )

    def update_weight_step(self, exercise_id: int, weight_step: float) -> None:
        if weight_step <= 0:
            raise ValueError('Weight step must be > 0')
        self._cursor.execute(
            "UPDATE Exercises SET weight_step = ? WHERE id = ?;",
            (weight_step, exercise_id),
        )

    def has_column(self, column_name: str) -> bool:
        self._cursor.execute(f"PRAGMA table_info({self.table_name});")
        return any(row[1] == column_name for row in self._cursor.fetchall())
