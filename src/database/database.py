import sqlite3
from datetime import date, datetime
from pathlib import Path

sqlite3.register_adapter(date, lambda value: value.isoformat())
sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=' '))

from . import migrations
from .models import Exercise, Session, SetRow, Template
from .suggestion import suggest_next
from .tables.exercises import (
    COLUMNS as EXERCISE_COLUMNS,
    _UNSET,
    BODYWEIGHT,
    CARDIO,
    DEFAULT_WEIGHT_STEP,
    NORMAL,
    STRENGTH,
    ExercisesTable,
)
from .tables.schedule import ScheduleTable
from .tables.sessions import CLOSED, OPEN, SessionsTable
from .tables.workouts import SetRecord, WorkoutsTable


def _now() -> str:
    return datetime.now().isoformat(sep=' ', timespec='seconds')


def _total_step(exercise: Exercise) -> float | None:
    """A barbell's step is per side; the stored weight is the whole bar, so the step doubles."""
    if exercise.weight_step is None:
        return None
    return exercise.weight_step * 2 if exercise.bar_weight else exercise.weight_step


class Database:
    """
    SQLite wrapper for exercises, sessions, schedule and sets.
    """

    def __init__(self, db_file: str) -> None:
        self.db_file = db_file
        self._connection = sqlite3.connect(db_file)
        self._connection.execute('PRAGMA foreign_keys = ON;')
        self._cursor = self._connection.cursor()
        self._exercises_table = ExercisesTable(self._cursor)
        self._sessions_table = SessionsTable(self._cursor)
        self._workouts_table = WorkoutsTable(self._cursor)
        self._schedule_table = ScheduleTable(self._cursor)
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        self._exercises_table.create()
        self._sessions_table.create()
        self._schedule_table.create()
        self._workouts_table.create()
        self._cursor.execute("""
            CREATE TABLE IF NOT EXISTS BodyWeights (
                date TEXT PRIMARY KEY,
                kg REAL NOT NULL CHECK(kg > 0)
            );
        """)
        self._cursor.execute("""
            CREATE TABLE IF NOT EXISTS Templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                position INTEGER NOT NULL
            );
        """)
        self._cursor.execute("""
            CREATE TABLE IF NOT EXISTS TemplateItems (
                template_id INTEGER NOT NULL REFERENCES Templates(id) ON DELETE CASCADE,
                exercise_id INTEGER NOT NULL REFERENCES Exercises(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                PRIMARY KEY (template_id, exercise_id)
            );
        """)
        if not self._sessions_table.has_column('template_id'):
            self._cursor.execute(
                'ALTER TABLE Sessions ADD COLUMN template_id INTEGER '
                'REFERENCES Templates(id) ON DELETE SET NULL;'
            )
        # Additive migration: per-set timestamps (older rows keep NULL).
        if not self._workouts_table.has_column('created_at'):
            self._cursor.execute('ALTER TABLE Workouts ADD COLUMN created_at TEXT;')
        self.commit()
        self._migrate()

    def _has_column(self, table: str, column: str) -> bool:
        rows = self._connection.execute(f'PRAGMA table_info({table});').fetchall()
        return any(row[1] == column for row in rows)

    def _user_version(self) -> int:
        return self._connection.execute('PRAGMA user_version;').fetchone()[0]

    def _migrate(self) -> None:
        rebuild = migrations.needs_exercises_rebuild(self._connection)
        workouts_rebuild = migrations.needs_workouts_rebuild(self._connection)
        stored_version = self._user_version()
        data = stored_version < migrations.DATA_VERSION
        has_data = self._connection.execute('SELECT COUNT(*) FROM Exercises;').fetchone()[0] > 0
        if (rebuild or workouts_rebuild or data) and has_data and self.db_file != ':memory:':
            # A safety copy before the first structural change of an existing database.
            backup = Path(f'{self.db_file}.bak_premigration')
            if not backup.exists():
                self.backup_to(backup)

        if rebuild:
            migrations.rebuild_exercises(
                self._connection, ExercisesTable.create_sql('Exercises_new', if_not_exists=False)
            )
        if workouts_rebuild:
            migrations.rebuild_workouts(
                self._connection, WorkoutsTable.create_sql('Workouts_new', if_not_exists=False)
            )
        if not self._exercises_table.has_column('archived'):
            self._connection.execute(
                'ALTER TABLE Exercises ADD COLUMN archived INTEGER NOT NULL DEFAULT 0;'
            )
        # Additive columns: nullable, so old rows stay valid and a fresh table already has them.
        for table, column, decl in (
            ('Exercises', 'bar_weight', 'REAL'),
            ('Exercises', 'cardio_kind', 'TEXT'),
            ('Schedule', 'distance', 'REAL'),
        ):
            if not self._has_column(table, column):
                self._connection.execute(f'ALTER TABLE {table} ADD COLUMN {column} {decl};')
        if data:
            migrations.migrate_data(self._connection, stored_version)
            self._connection.execute(f'PRAGMA user_version = {migrations.DATA_VERSION};')
        self.commit()

    def commit(self) -> None:
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    def backup_to(self, target_path: str | Path) -> None:
        """Write a consistent copy of the live database to ``target_path``."""
        self.commit()
        target = sqlite3.connect(str(target_path))
        try:
            self._connection.backup(target)
        finally:
            target.close()

    # --- Exercises ---

    def add_exercise(
        self,
        exercise_name: str,
        alias: str = None,
        target_muscle_group: str = None,
        exercise_type: str = STRENGTH,
        weight_type: str = NORMAL,
        machine_settings: str = None,
        weight_step: float = None,
        cardio_kind: str = None,
    ) -> None:
        self._exercises_table.add_exercise(
            exercise_name,
            alias,
            target_muscle_group,
            exercise_type,
            weight_type,
            machine_settings,
            weight_step,
            cardio_kind=cardio_kind,
        )
        self.commit()

    def get_exercise(self, exercise_name: str, may_be_alias: bool = True) -> Exercise | None:
        return self._exercises_table.get_exercise(exercise_name, may_be_alias)

    def get_exercise_by_id(self, exercise_id: int) -> Exercise | None:
        return self._exercises_table.get_exercise_by_id(exercise_id)

    def get_exercise_id(self, exercise_name: str, may_be_alias: bool = True) -> int | None:
        return self._exercises_table.get_exercise_id(exercise_name, may_be_alias)

    def get_all_exercises(self, include_archived: bool = False) -> list[Exercise]:
        return self._exercises_table.get_all_data(include_archived=include_archived)

    def get_archived_exercises(self) -> list[Exercise]:
        return [item for item in self._exercises_table.get_all_data() if item.archived]

    def set_archived(self, exercise_id: int, archived: bool) -> None:
        self._exercises_table.set_archived(exercise_id, archived)
        self.commit()

    def update_exercise(
        self,
        exercise_id: int,
        *,
        name=_UNSET,
        alias=_UNSET,
        target_muscle_group=_UNSET,
        weight_type=_UNSET,
        weight_step=_UNSET,
    ) -> None:
        """Edit exercise attributes; only the passed ones change."""
        current = self._exercises_table.get_exercise_by_id(exercise_id)
        if current is None:
            raise ValueError('Тренажёр не найден.')
        if current.type == CARDIO and (weight_type is not _UNSET or weight_step is not _UNSET):
            raise ValueError('У кардио нет веса.')
        if weight_type is not _UNSET and weight_type != BODYWEIGHT and weight_step is _UNSET:
            if current.weight_step is None:
                weight_step = DEFAULT_WEIGHT_STEP
        try:
            self._exercises_table.update_fields(
                exercise_id,
                name=name,
                alias=alias,
                target_muscle_group=target_muscle_group,
                weight_type=weight_type,
                weight_step=weight_step,
            )
        except Exception:
            self._connection.rollback()
            raise
        self.commit()

    def exercise_usage(self, exercise_id: int) -> tuple[int, int]:
        """How many sets and workouts an exercise has in the history."""
        self._cursor.execute("""--sql
            SELECT COUNT(W.id), COUNT(DISTINCT S.id)
            FROM Schedule S
            LEFT JOIN Workouts W ON W.schedule_id = S.id
            WHERE S.exercise_id = ?;
        """, (exercise_id,))
        sets, workouts = self._cursor.fetchone()
        return sets, workouts

    def typical_order(self) -> dict[int, float]:
        """Average position of each exercise within a workout (smaller = earlier)."""
        self._cursor.execute(
            'SELECT exercise_id, AVG(order_number) FROM Schedule GROUP BY exercise_id;'
        )
        return {exercise_id: float(avg) for exercise_id, avg in self._cursor.fetchall()}

    def set_counts(self, session_id: int) -> dict[int, int]:
        """Sets logged per exercise in one session: ``{exercise_id: count}``."""
        self._cursor.execute("""--sql
            SELECT S.exercise_id, COUNT(W.id)
            FROM Schedule S
            LEFT JOIN Workouts W ON W.schedule_id = S.id
            WHERE S.session_id = ?
            GROUP BY S.exercise_id;
        """, (session_id,))
        return {exercise_id: count for exercise_id, count in self._cursor.fetchall() if count}

    def get_muscle_groups(self) -> list[str]:
        return self._exercises_table.get_muscle_groups()

    def _require_exercise(self, exercise_name: str) -> Exercise:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        return exercise

    def update_machine_settings(self, exercise_name: str, machine_settings: str | None) -> None:
        exercise = self._require_exercise(exercise_name)
        self._exercises_table.update_machine_settings(exercise.id, machine_settings)
        self.commit()

    def update_weight_step(self, exercise_name: str, weight_step: float) -> None:
        exercise = self._require_exercise(exercise_name)
        if exercise.type == CARDIO:
            raise ValueError('Cardio exercises have no weight step')
        self._exercises_table.update_weight_step(exercise.id, weight_step)
        self.commit()

    def delete_exercise(self, exercise_name: str) -> None:
        exercise = self._require_exercise(exercise_name)
        self._cursor.execute('SELECT id FROM Schedule WHERE exercise_id = ?;', (exercise.id,))
        for (schedule_id,) in self._cursor.fetchall():
            self._workouts_table.delete_workouts_by_schedule(schedule_id)
        self._schedule_table.delete_schedule_by_exercise(exercise.id)
        self._exercises_table.delete_by_id(exercise.id)
        self.commit()

    # --- Sessions ---

    def open_session(self, workout_date: date | None = None) -> Session:
        """
        Open today's session, continue an open one, or reopen a closed day.
        """
        explicit = workout_date is not None
        workout_date = workout_date or date.today()
        open_session = self._sessions_table.get_open_session()

        # Without an explicit date, keep working in a still-open (forgotten) earlier session.
        if (
            not explicit
            and open_session is not None
            and open_session.date != str(workout_date)
        ):
            return open_session

        existing = self._sessions_table.get_by_date(workout_date)
        if existing is not None:
            if existing.status == CLOSED:
                if open_session is not None and open_session.id != existing.id:
                    self._sessions_table.set_status(open_session.id, CLOSED)
                self._sessions_table.set_status(existing.id, OPEN)
                self.commit()
                return self._sessions_table.get_by_id(existing.id)
            return existing

        if open_session is not None:
            self._sessions_table.set_status(open_session.id, CLOSED)

        session_id = self._sessions_table.add_session(workout_date, OPEN)
        self.commit()
        return self._sessions_table.get_by_id(session_id)

    def close_session(self, session_id: int | None = None) -> Session:
        if session_id is None:
            session = self._sessions_table.get_open_session()
            if session is None:
                raise ValueError('No open session')
            session_id = session.id
        if self._sessions_table.get_by_id(session_id) is None:
            raise ValueError(f'No session with id {session_id}')
        self._sessions_table.set_status(session_id, CLOSED)
        self.commit()
        return self._sessions_table.get_by_id(session_id)

    def get_open_session(self) -> Session | None:
        return self._sessions_table.get_open_session()

    def get_session_by_date(self, workout_date: date) -> Session | None:
        return self._sessions_table.get_by_date(workout_date)

    def get_session_by_id(self, session_id: int) -> Session | None:
        return self._sessions_table.get_by_id(session_id)

    def get_all_sessions(self) -> list[Session]:
        return self._sessions_table.get_all_data()

    def get_all_dates(self) -> list[date]:
        self._cursor.execute('SELECT date FROM Sessions ORDER BY date;')
        return [datetime.strptime(row[0], '%Y-%m-%d').date() for row in self._cursor.fetchall()]

    def workout_days(self) -> list[date]:
        """Days with at least one logged set (an empty open session is not a visit)."""
        self._cursor.execute("""
            SELECT DISTINCT S.date FROM Sessions S
            JOIN Schedule SC ON SC.session_id = S.id
            JOIN Workouts W ON W.schedule_id = SC.id
            ORDER BY S.date;
        """)
        return [date.fromisoformat(row[0]) for row in self._cursor.fetchall()]

    # --- Workout templates ---

    def templates(self) -> list[Template]:
        """Templates in their rotation order."""
        self._cursor.execute('SELECT id, name, position FROM Templates ORDER BY position, id;')
        return [Template._make(row) for row in self._cursor.fetchall()]

    def get_template(self, template_id: int) -> Template | None:
        self._cursor.execute(
            'SELECT id, name, position FROM Templates WHERE id = ?;', (template_id,)
        )
        row = self._cursor.fetchone()
        return Template._make(row) if row else None

    def template_exercises(self, template_id: int) -> list[Exercise]:
        """Machines of a template in the template's order (archived ones included)."""
        columns = ', '.join(f'E.{name}' for name in EXERCISE_COLUMNS.split(', '))
        self._cursor.execute(
            f'SELECT {columns} FROM TemplateItems T JOIN Exercises E ON E.id = T.exercise_id '
            'WHERE T.template_id = ? ORDER BY T.position;',
            (template_id,),
        )
        return [Exercise._make(row) for row in self._cursor.fetchall()]

    def create_template(self, name: str, exercise_ids: list[int] | tuple[int, ...] = ()) -> int:
        name = name.strip()
        if not name:
            raise ValueError('Template name is empty')
        self._cursor.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM Templates;')
        position = self._cursor.fetchone()[0]
        try:
            self._cursor.execute(
                'INSERT INTO Templates (name, position) VALUES (?, ?);', (name, position)
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'Template "{name}" already exists') from exc
        template_id = self._cursor.lastrowid
        for index, exercise_id in enumerate(dict.fromkeys(exercise_ids), 1):
            self._cursor.execute(
                'INSERT INTO TemplateItems (template_id, exercise_id, position) VALUES (?, ?, ?);',
                (template_id, exercise_id, index),
            )
        self.commit()
        return template_id

    def rename_template(self, template_id: int, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError('Template name is empty')
        try:
            self._cursor.execute('UPDATE Templates SET name = ? WHERE id = ?;', (name, template_id))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'Template "{name}" already exists') from exc
        self.commit()

    def delete_template(self, template_id: int) -> None:
        self._cursor.execute('DELETE FROM Templates WHERE id = ?;', (template_id,))
        self.commit()

    def add_template_item(self, template_id: int, exercise_id: int) -> None:
        self._cursor.execute(
            'SELECT COALESCE(MAX(position), 0) + 1 FROM TemplateItems WHERE template_id = ?;',
            (template_id,),
        )
        position = self._cursor.fetchone()[0]
        self._cursor.execute(
            'INSERT OR IGNORE INTO TemplateItems (template_id, exercise_id, position) VALUES (?, ?, ?);',
            (template_id, exercise_id, position),
        )
        self.commit()

    def remove_template_item(self, template_id: int, exercise_id: int) -> None:
        self._cursor.execute(
            'DELETE FROM TemplateItems WHERE template_id = ? AND exercise_id = ?;',
            (template_id, exercise_id),
        )
        self._renumber_template(template_id)
        self.commit()

    def _renumber_template(self, template_id: int) -> None:
        self._cursor.execute(
            'SELECT exercise_id FROM TemplateItems WHERE template_id = ? ORDER BY position;',
            (template_id,),
        )
        for index, (exercise_id,) in enumerate(self._cursor.fetchall(), 1):
            self._cursor.execute(
                'UPDATE TemplateItems SET position = ? WHERE template_id = ? AND exercise_id = ?;',
                (index, template_id, exercise_id),
            )

    def move_template_item(self, template_id: int, exercise_id: int, delta: int) -> None:
        """Shift a machine up (``-1``) or down (``+1``) inside a template."""
        ids = [item.id for item in self.template_exercises(template_id)]
        if exercise_id not in ids:
            return
        index = ids.index(exercise_id)
        target = index + delta
        if not 0 <= target < len(ids):
            return
        ids[index], ids[target] = ids[target], ids[index]
        for position, item_id in enumerate(ids, 1):
            self._cursor.execute(
                'UPDATE TemplateItems SET position = ? WHERE template_id = ? AND exercise_id = ?;',
                (position, template_id, item_id),
            )
        self.commit()

    def move_template(self, template_id: int, delta: int) -> None:
        """Shift a template earlier (``-1``) or later (``+1``) in the rotation."""
        ids = [item.id for item in self.templates()]
        if template_id not in ids:
            return
        index = ids.index(template_id)
        target = index + delta
        if not 0 <= target < len(ids):
            return
        ids[index], ids[target] = ids[target], ids[index]
        for position, item_id in enumerate(ids, 1):
            self._cursor.execute('UPDATE Templates SET position = ? WHERE id = ?;', (position, item_id))
        self.commit()

    def set_session_template(self, session_id: int, template_id: int | None) -> None:
        self._cursor.execute(
            'UPDATE Sessions SET template_id = ? WHERE id = ?;', (template_id, session_id)
        )
        self.commit()

    def session_template_id(self, session_id: int) -> int | None:
        self._cursor.execute('SELECT template_id FROM Sessions WHERE id = ?;', (session_id,))
        row = self._cursor.fetchone()
        return row[0] if row else None

    def last_template_session(self) -> tuple[int, date] | None:
        """The latest workout that used a template: ``(template_id, day)``."""
        self._cursor.execute("""
            SELECT S.template_id, S.date FROM Sessions S
            WHERE S.template_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM Schedule SC JOIN Workouts W ON W.schedule_id = SC.id
                          WHERE SC.session_id = S.id)
            ORDER BY S.date DESC, S.id DESC LIMIT 1;
        """)
        row = self._cursor.fetchone()
        return (row[0], date.fromisoformat(row[1])) if row else None

    def next_template(self) -> Template | None:
        """The template that follows the last used one in the rotation (the first when none yet)."""
        templates = self.templates()
        if not templates:
            return None
        last = self.last_template_session()
        if last is None:
            return templates[0]
        ids = [item.id for item in templates]
        if last[0] not in ids:
            return templates[0]
        return templates[(ids.index(last[0]) + 1) % len(templates)]

    def session_exercise_ids(self, session_id: int) -> list[int]:
        """Machines done in a workout, in the order they were done."""
        self._cursor.execute(
            'SELECT exercise_id FROM Schedule WHERE session_id = ? ORDER BY order_number;',
            (session_id,),
        )
        return [row[0] for row in self._cursor.fetchall()]

    # --- Body weight ---

    def set_body_weight(self, day: date, kg: float) -> None:
        if not kg > 0:
            raise ValueError('Body weight must be positive')
        self._cursor.execute(
            'INSERT INTO BodyWeights (date, kg) VALUES (?, ?) '
            'ON CONFLICT(date) DO UPDATE SET kg = excluded.kg;',
            (day.isoformat(), float(kg)),
        )
        self.commit()

    def delete_body_weight(self, day: date) -> None:
        self._cursor.execute('DELETE FROM BodyWeights WHERE date = ?;', (day.isoformat(),))
        self.commit()

    def body_weights(self) -> list[tuple[date, float]]:
        """Every measurement, oldest first."""
        self._cursor.execute('SELECT date, kg FROM BodyWeights ORDER BY date;')
        return [(date.fromisoformat(row[0]), row[1]) for row in self._cursor.fetchall()]

    def last_body_weight(self) -> tuple[date, float] | None:
        entries = self.body_weights()
        return entries[-1] if entries else None

    def delete_session(self, session_id: int) -> None:
        for schedule_id, *_rest in self._schedule_table.get_by_session(session_id):
            self._workouts_table.delete_workouts_by_schedule(schedule_id)
        self._schedule_table.delete_schedule_by_session(session_id)
        self._sessions_table.delete_by_id(session_id)
        self.commit()

    def move_session_date(self, session_id: int, new_date: date) -> None:
        """Change the date of a workout; refuses when that day already has one."""
        session = self._sessions_table.get_by_id(session_id)
        if session is None:
            raise ValueError('Тренировка не найдена.')
        if session.date == str(new_date):
            return
        if self._sessions_table.get_by_date(new_date) is not None:
            raise ValueError('На эту дату уже есть тренировка.')
        self._sessions_table.set_date(session_id, new_date)
        self.commit()

    def get_last_session(self) -> Session | None:
        """The workout with the latest date (open or closed)."""
        self._cursor.execute(
            'SELECT id, date, status FROM Sessions ORDER BY date DESC LIMIT 1;'
        )
        row = self._cursor.fetchone()
        return Session._make(row) if row else None

    def delete_workout_by_date(self, workout_date: date) -> None:
        session = self._sessions_table.get_by_date(workout_date)
        if session is not None:
            self.delete_session(session.id)

    # --- Sets ---

    def _resolve_schedule(
        self,
        session_id: int,
        exercise_name: str,
        order_number: int | None = None,
    ) -> tuple[tuple, Exercise]:
        exercise = self._require_exercise(exercise_name)
        schedule = self._schedule_table.get_by_session_and_exercise(session_id, exercise.id)
        if schedule is not None:
            return schedule, exercise

        if order_number is None:
            order_number = self._schedule_table.next_order_number(session_id)
        schedule_id = self._schedule_table.add_schedule_record(
            session_id, exercise.id, order_number
        )
        return (schedule_id, session_id, exercise.id, order_number), exercise

    def add_set(
        self,
        exercise_name: str,
        weight: float = None,
        repetitions: int = None,
        time: int = None,
        speed: float = None,
        units: str = None,
        feeling: int = None,
        session_id: int = None,
        workout_date: date = None,
        order_number: int = None,
        created_at: str = None,
        level: float = None,
        rpm_min: int = None,
        rpm_max: int = None,
    ) -> int:
        if session_id is None:
            session = self.open_session(workout_date)
        else:
            session = self._sessions_table.get_by_id(session_id)
            if session is None:
                raise ValueError(f'No session with id {session_id}')
        session_id = session.id
        if created_at is None and session.date == str(date.today()):
            created_at = _now()  # sets of a backdated workout carry no clock time

        schedule, exercise = self._resolve_schedule(
            session_id, exercise_name, order_number=order_number
        )
        schedule_id = schedule[0]

        if units is None and level is None:
            units = 'kph' if exercise.type == CARDIO else 'kg'

        set_record = SetRecord(
            schedule_id=schedule_id,
            position=self._workouts_table.next_position(schedule_id),
            weight=weight,
            repetitions=repetitions,
            time=time,
            speed=speed,
            units=units,
            feeling=feeling,
            created_at=created_at,
            level=level,
            rpm_min=rpm_min,
            rpm_max=rpm_max,
        )
        set_id = self._workouts_table.add_set(set_record)
        self.commit()
        return set_id

    def get_set(self, set_id: int) -> SetRow | None:
        return self._workouts_table.get_set(set_id)

    def update_set_by_id(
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
        row = self._workouts_table.get_set(set_id)
        if row is None:
            raise ValueError('Подход не найден')
        self._workouts_table.update_set(
            set_id,
            weight=weight,
            repetitions=repetitions,
            time=time,
            speed=speed,
            units=units if units is not None else row.units,
            feeling=feeling,
            level=level,
            rpm_min=rpm_min,
            rpm_max=rpm_max if rpm_max is not None else rpm_min,
        )
        self.commit()

    def delete_set_by_id(self, set_id: int) -> None:
        row = self._workouts_table.get_set(set_id)
        if row is None:
            raise ValueError('Подход не найден')
        self._workouts_table.delete_set(set_id)
        if self._workouts_table.count_sets(row.schedule_id) == 0:
            self._schedule_table.delete_by_id(row.schedule_id)
        self.commit()

    def get_sets_for_exercise(
        self,
        exercise_name: str,
        session_id: int = None,
        workout_date: date = None,
    ) -> list[SetRow]:
        if session_id is None:
            if workout_date is None:
                session = self.get_open_session()
            else:
                session = self.get_session_by_date(workout_date)
            if session is None:
                return []
            session_id = session.id

        exercise = self._require_exercise(exercise_name)
        schedule = self._schedule_table.get_by_session_and_exercise(session_id, exercise.id)
        if schedule is None:
            return []
        return self._workouts_table.get_sets_by_schedule(schedule[0])

    def get_previous_sets(self, exercise_name: str, before_session_id: int | None = None) -> list[dict]:
        exercise = self._require_exercise(exercise_name)

        params: list = [exercise.id]
        date_filter = ''
        if before_session_id is not None:
            before = self._sessions_table.get_by_id(before_session_id)
            if before is not None:
                date_filter = 'AND Sess.date < ?'
                params.append(before.date)

        self._cursor.execute(f"""--sql
            SELECT Sess.id
            FROM Schedule S
            JOIN Sessions Sess ON S.session_id = Sess.id
            WHERE S.exercise_id = ? AND Sess.status = 'closed' {date_filter}
            ORDER BY Sess.date DESC
            LIMIT 1;
        """, params)
        previous_session = self._cursor.fetchone()
        if previous_session is None:
            return []

        schedule = self._schedule_table.get_by_session_and_exercise(
            previous_session[0], exercise.id
        )
        if schedule is None:
            return []
        return [row._asdict() for row in self._workouts_table.get_sets_by_schedule(schedule[0])]

    def get_suggestion(
        self,
        exercise_name: str,
        session_id: int | None = None,
        stage_index: int | None = None,
    ) -> dict | None:
        exercise = self._require_exercise(exercise_name)
        previous = self.get_previous_sets(exercise_name, before_session_id=session_id)
        return suggest_next(
            previous_sets=previous,
            weight_type=exercise.weight_type,
            weight_step=_total_step(exercise),
            stage_index=stage_index,
        )

    def get_all_workouts(self) -> list[SetRow]:
        return self._workouts_table.get_all_data()

    def delete_workout(self, workout_date: date, exercise_name: str) -> None:
        exercise = self._require_exercise(exercise_name)
        session = self._sessions_table.get_by_date(workout_date)
        schedule = (
            self._schedule_table.get_by_session_and_exercise(session.id, exercise.id)
            if session is not None else None
        )
        if schedule is None:
            raise ValueError(f'No workout found for {exercise_name} on {workout_date}')
        self._workouts_table.delete_workouts_by_schedule(schedule[0])
        self._schedule_table.delete_by_id(schedule[0])
        self.commit()

    # --- Reports ---

    def last_set_time(self, session_id: int) -> datetime | None:
        """Timestamp of the most recent set logged in the session (if known)."""
        self._cursor.execute("""--sql
            SELECT MAX(W.created_at)
            FROM Workouts W
            JOIN Schedule S ON W.schedule_id = S.id
            WHERE S.session_id = ?;
        """, (session_id,))
        value = self._cursor.fetchone()[0]
        return datetime.fromisoformat(value) if value else None

    def session_log(self, workout_date: date) -> list[dict]:
        """
        Exercises of a day with their sets, in workout order.
        """
        self._cursor.execute("""--sql
            SELECT E.id, E.name, E.alias, S.order_number, E.type, E.weight_type,
                   E.cardio_kind, E.bar_weight, S.distance,
                   W.id, W.position, W.weight, W.repetitions, W.time, W.speed, W.units,
                   W.feeling, W.created_at, W.level, W.rpm_min, W.rpm_max
            FROM Sessions Sess
            JOIN Schedule S ON Sess.id = S.session_id
            JOIN Exercises E ON S.exercise_id = E.id
            LEFT JOIN Workouts W ON S.id = W.schedule_id
            WHERE Sess.date = ?
            ORDER BY S.order_number, W.position;
        """, (workout_date,))
        grouped: dict[int, dict] = {}
        for row in self._cursor.fetchall():
            entry = grouped.setdefault(row[0], {
                'exercise_id': row[0],
                'name': row[1],
                'alias': row[2],
                'order': row[3],
                'type': row[4],
                'weight_type': row[5],
                'cardio_kind': row[6],
                'bar_weight': row[7],
                'distance': row[8],
                'sets': [],
            })
            if row[9] is not None:
                entry['sets'].append({
                    'id': row[9],
                    'position': row[10],
                    'weight': row[11],
                    'repetitions': row[12],
                    'time': row[13],
                    'speed': row[14],
                    'units': row[15],
                    'feeling': row[16],
                    'created_at': row[17],
                    'level': row[18],
                    'rpm_min': row[19],
                    'rpm_max': row[20],
                })
        return list(grouped.values())

    def exercise_history(self, exercise_id: int) -> list[tuple[str, list[SetRow]]]:
        """All sets of one exercise grouped by day: [(iso_date, [sets])] oldest first."""
        self._cursor.execute("""--sql
            SELECT Sess.date, W.id, W.schedule_id, W.feeling, W.position, W.weight,
                   W.repetitions, W.time, W.speed, W.units, W.created_at,
                   W.level, W.rpm_min, W.rpm_max
            FROM Workouts W
            JOIN Schedule S ON W.schedule_id = S.id
            JOIN Sessions Sess ON S.session_id = Sess.id
            WHERE S.exercise_id = ?
            ORDER BY Sess.date, W.position;
        """, (exercise_id,))
        days: dict[str, list[SetRow]] = {}
        for row in self._cursor.fetchall():
            days.setdefault(row[0], []).append(SetRow._make(row[1:]))
        return list(days.items())

    def schedule_distance(self, session_id: int, exercise_id: int) -> float | None:
        self._cursor.execute(
            'SELECT distance FROM Schedule WHERE session_id = ? AND exercise_id = ?;',
            (session_id, exercise_id),
        )
        row = self._cursor.fetchone()
        return row[0] if row else None

    def set_schedule_distance(self, session_id: int, exercise_id: int, distance: float | None) -> None:
        self._cursor.execute(
            'UPDATE Schedule SET distance = ? WHERE session_id = ? AND exercise_id = ?;',
            (distance, session_id, exercise_id),
        )
        self.commit()

    def exercise_distances(self, exercise_id: int) -> dict[str, float]:
        """Entered distance (km) of each day this exercise was done."""
        self._cursor.execute("""--sql
            SELECT Sess.date, S.distance
            FROM Schedule S JOIN Sessions Sess ON Sess.id = S.session_id
            WHERE S.exercise_id = ? AND S.distance IS NOT NULL;
        """, (exercise_id,))
        return {row[0]: row[1] for row in self._cursor.fetchall()}
