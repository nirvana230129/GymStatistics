import sqlite3
from .table import Table
from ..models import Exercise

STRENGTH = 'strength'
CARDIO = 'cardio'
NORMAL = 'normal'
ASSISTED = 'assisted'
BODYWEIGHT = 'bodyweight'
WEIGHT_TYPES = (NORMAL, ASSISTED, BODYWEIGHT)
DEFAULT_WEIGHT_STEP = 2.5
COLUMNS = (
    'id, name, alias, target_muscle_group, type, weight_type, '
    'machine_settings, weight_step, archived, bar_weight, cardio_kind'
)
BIKE = 'bike'
TREADMILL = 'treadmill'
_UNSET = object()


class ExercisesTable(Table):
    """
    `Exercises` table: exercises and their attributes.
    """

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        super().__init__('Exercises', cursor)

    @staticmethod
    def create_sql(table_name: str = 'Exercises', if_not_exists: bool = True) -> str:
        guard = 'IF NOT EXISTS ' if if_not_exists else ''
        return f"""--sql
            CREATE TABLE {guard}{table_name} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                alias TEXT UNIQUE,
                target_muscle_group TEXT,
                type TEXT NOT NULL CHECK(type IN ('strength', 'cardio')),
                weight_type TEXT CHECK(
                    weight_type IN ('normal', 'assisted', 'bodyweight') OR weight_type IS NULL
                ),
                machine_settings TEXT,
                weight_step REAL CHECK(weight_step IS NULL OR weight_step > 0),
                archived INTEGER NOT NULL DEFAULT 0,
                bar_weight REAL CHECK(bar_weight IS NULL OR bar_weight > 0),
                cardio_kind TEXT CHECK(cardio_kind IN ('treadmill', 'bike') OR cardio_kind IS NULL),
                CHECK(
                    (type = 'strength' AND weight_type IN ('normal', 'assisted', 'bodyweight'))
                    OR
                    (type = 'cardio' AND weight_type IS NULL)
                )
            );
        """

    def create(self) -> None:
        self._cursor.execute(self.create_sql())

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
        cardio_kind: str = None,
    ) -> int:
        if exercise_type not in (STRENGTH, CARDIO):
            raise ValueError("Exercise type must be 'strength' or 'cardio'")
        if exercise_type == CARDIO:
            weight_type = None
            weight_step = None
            cardio_kind = cardio_kind or TREADMILL
            if cardio_kind not in (TREADMILL, BIKE):
                raise ValueError("Cardio kind must be 'treadmill' or 'bike'")
        else:
            cardio_kind = None
            if weight_type not in WEIGHT_TYPES:
                raise ValueError(
                    "Weight type must be 'normal', 'assisted' or 'bodyweight' for strength exercises"
                )
            if weight_type == BODYWEIGHT:
                weight_step = None
            elif weight_step is None:
                weight_step = DEFAULT_WEIGHT_STEP
            if weight_step is not None and weight_step <= 0:
                raise ValueError('Weight step must be > 0')

        if alias == '':
            alias = None
        if target_muscle_group == '':
            target_muscle_group = None
        if machine_settings == '':
            machine_settings = None

        columns = (
            'name, alias, target_muscle_group, type, weight_type, machine_settings, weight_step, '
            'cardio_kind'
        )
        values = (
            exercise_name,
            alias,
            target_muscle_group,
            exercise_type,
            weight_type,
            machine_settings,
            weight_step,
            cardio_kind,
        )

        if exercise_id is None:
            self._cursor.execute(
                f"INSERT INTO Exercises ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                values,
            )
        else:
            self._cursor.execute(
                f"INSERT INTO Exercises (id, {columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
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

    def get_exercise(self, exercise_name: str, may_be_alias: bool = False) -> Exercise | None:
        columns = COLUMNS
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
        row = self._cursor.fetchone()
        return Exercise._make(row) if row else None

    def get_exercise_by_id(self, exercise_id: int) -> Exercise | None:
        self._cursor.execute(
            f"SELECT {COLUMNS} FROM Exercises WHERE id = ?;",
            (exercise_id,),
        )
        row = self._cursor.fetchone()
        return Exercise._make(row) if row else None

    def get_all_data(self, include_archived: bool = True) -> list[Exercise]:
        where = '' if include_archived else 'WHERE archived = 0'
        self._cursor.execute(f"SELECT {COLUMNS} FROM Exercises {where} ORDER BY id;")
        return [Exercise._make(row) for row in self._cursor.fetchall()]

    def get_muscle_groups(self) -> list[str]:
        self._cursor.execute("""--sql
            SELECT DISTINCT target_muscle_group FROM Exercises
            WHERE target_muscle_group IS NOT NULL AND archived = 0
            ORDER BY target_muscle_group COLLATE NOCASE;
        """)
        return [row[0] for row in self._cursor.fetchall()]

    def set_archived(self, exercise_id: int, archived: bool) -> None:
        self._cursor.execute(
            "UPDATE Exercises SET archived = ? WHERE id = ?;",
            (1 if archived else 0, exercise_id),
        )

    def update_fields(
        self,
        exercise_id: int,
        *,
        name=_UNSET,
        alias=_UNSET,
        target_muscle_group=_UNSET,
        weight_type=_UNSET,
        weight_step=_UNSET,
    ) -> None:
        """Change only the passed attributes (``None`` clears alias/group)."""
        changes: dict = {}
        if name is not _UNSET:
            if not name or not str(name).strip():
                raise ValueError('Название не может быть пустым.')
            changes['name'] = str(name).strip()
        if alias is not _UNSET:
            changes['alias'] = (str(alias).strip() or None) if alias is not None else None
        if target_muscle_group is not _UNSET:
            changes['target_muscle_group'] = (
                (str(target_muscle_group).strip() or None) if target_muscle_group is not None else None
            )
        if weight_type is not _UNSET:
            if weight_type not in WEIGHT_TYPES:
                raise ValueError('Неизвестный тип веса.')
            changes['weight_type'] = weight_type
        if weight_step is not _UNSET:
            if weight_step is not None and weight_step <= 0:
                raise ValueError('Weight step must be > 0')
            changes['weight_step'] = weight_step
        if not changes:
            return
        assignments = ', '.join(f'{column} = ?' for column in changes)
        self._cursor.execute(
            f"UPDATE Exercises SET {assignments} WHERE id = ?;",
            (*changes.values(), exercise_id),
        )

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
