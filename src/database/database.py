import sqlite3
from datetime import date, datetime
from pathlib import Path

sqlite3.register_adapter(date, lambda value: value.isoformat())
sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=' '))

from . import migrations
from .models import Exercise, Session, SetRow
from .suggestion import suggest_next
from .tables.exercises import (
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
        # Additive migration: per-set timestamps (older rows keep NULL).
        if not self._workouts_table.has_column('created_at'):
            self._cursor.execute('ALTER TABLE Workouts ADD COLUMN created_at TEXT;')
        self.commit()
        self._migrate()

    def _user_version(self) -> int:
        return self._connection.execute('PRAGMA user_version;').fetchone()[0]

    def _migrate(self) -> None:
        rebuild = migrations.needs_exercises_rebuild(self._connection)
        stored_version = self._user_version()
        data = stored_version < migrations.DATA_VERSION
        has_data = self._connection.execute('SELECT COUNT(*) FROM Exercises;').fetchone()[0] > 0
        if (rebuild or data) and has_data and self.db_file != ':memory:':
            # A safety copy before the first structural change of an existing database.
            backup = Path(f'{self.db_file}.bak_premigration')
            if not backup.exists():
                self.backup_to(backup)

        if rebuild:
            migrations.rebuild_exercises(
                self._connection, ExercisesTable.create_sql('Exercises_new', if_not_exists=False)
            )
        if not self._exercises_table.has_column('archived'):
            self._connection.execute(
                'ALTER TABLE Exercises ADD COLUMN archived INTEGER NOT NULL DEFAULT 0;'
            )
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
    ) -> None:
        self._exercises_table.add_exercise(
            exercise_name,
            alias,
            target_muscle_group,
            exercise_type,
            weight_type,
            machine_settings,
            weight_step,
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

        if units is None:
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
            weight_step=exercise.weight_step,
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
                   W.id, W.position, W.weight, W.repetitions, W.time, W.speed, W.units,
                   W.feeling, W.created_at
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
                'sets': [],
            })
            if row[6] is not None:
                entry['sets'].append({
                    'id': row[6],
                    'position': row[7],
                    'weight': row[8],
                    'repetitions': row[9],
                    'time': row[10],
                    'speed': row[11],
                    'units': row[12],
                    'feeling': row[13],
                    'created_at': row[14],
                })
        return list(grouped.values())

    def exercise_history(self, exercise_id: int) -> list[tuple[str, list[SetRow]]]:
        """All sets of one exercise grouped by day: [(iso_date, [sets])] oldest first."""
        self._cursor.execute("""--sql
            SELECT Sess.date, W.id, W.schedule_id, W.feeling, W.position, W.weight,
                   W.repetitions, W.time, W.speed, W.units, W.created_at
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
