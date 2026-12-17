import sqlite3
from datetime import date, datetime

sqlite3.register_adapter(date, lambda value: value.isoformat())
sqlite3.register_adapter(datetime, lambda value: value.isoformat(sep=' '))

from .tables.exercises import (
    ExercisesTable,
    STRENGTH,
    CARDIO,
    NORMAL,
    ASSISTED,
    DEFAULT_WEIGHT_STEP,
)
from .tables.workouts import SetRecord, WorkoutsTable
from .tables.schedule import ScheduleTable
from .tables.sessions import SessionsTable, OPEN, CLOSED
from .suggestion import suggest_next
import matplotlib.pyplot as plt
from matplotlib.dates import DateFormatter

CARDIO_EXERCISES = {'Treadmill'}
ASSISTED_EXERCISES = {'Neutral Pull Up', 'Wide Pull Up'}


class Database:
    """
    SQLite wrapper for exercises, sessions, schedule and sets.
    """

    def __init__(self, db_file: str) -> None:
        self._connection = sqlite3.connect(db_file)
        self._connection.execute('PRAGMA foreign_keys = ON;')
        self._cursor = self._connection.cursor()
        self._exercises_table = ExercisesTable(self._cursor)
        self._sessions_table = SessionsTable(self._cursor)
        self._workouts_table = WorkoutsTable(self._cursor)
        self._schedule_table = ScheduleTable(self._cursor)
        self.migrate_if_needed()
        self._ensure_tables()

    def _table_exists(self, table_name: str) -> bool:
        self._cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?;",
            (table_name,),
        )
        return self._cursor.fetchone() is not None

    def _ensure_tables(self) -> None:
        self._exercises_table.create()
        self._sessions_table.create()
        self._schedule_table.create()
        self._workouts_table.create()
        self.commit()

    def _infer_exercise_types(self, exercise_name: str) -> tuple[str, str | None]:
        if exercise_name in CARDIO_EXERCISES:
            return CARDIO, None
        if exercise_name in ASSISTED_EXERCISES:
            return STRENGTH, ASSISTED
        return STRENGTH, NORMAL

    def migrate_if_needed(self) -> None:
        """
        Migrate legacy schemas while preserving readable Schedule/Workouts data.
        """
        if not self._table_exists('Exercises'):
            return

        # Stage 1: add type/weight_type/machine_settings to Exercises if missing.
        if not self._exercises_table.has_column('type'):
            self._migrate_legacy_exercises_types()

        # Stage 2: add weight_step if missing.
        if not self._exercises_table.has_column('weight_step'):
            self._cursor.execute(
                "ALTER TABLE Exercises ADD COLUMN weight_step REAL "
                "CHECK(weight_step IS NULL OR weight_step > 0);"
            )
            self._cursor.execute(
                "UPDATE Exercises SET weight_step = ? "
                "WHERE type = 'strength' AND weight_step IS NULL;",
                (DEFAULT_WEIGHT_STEP,),
            )
            self.commit()

        # Stage 3: move to Sessions + per-set Workouts if needed.
        needs_session_migration = (
            self._table_exists('Schedule')
            and self._schedule_table.has_column('date')
        ) or (
            self._table_exists('Workouts')
            and self._workouts_table.has_column('sets')
        )
        if needs_session_migration:
            self._migrate_to_sessions_and_sets()

        # Drop unread legacy table left from early prototypes.
        if self._table_exists('WorkoutSessions'):
            self._cursor.execute('DROP TABLE IF EXISTS WorkoutSessions;')
            self.commit()

    def _migrate_legacy_exercises_types(self) -> None:
        exercises = self._exercises_table.get_all_data()
        schedule = self._schedule_table.get_all_data() if self._table_exists('Schedule') else []
        workouts = self._workouts_table.get_all_data() if self._table_exists('Workouts') else []

        self._workouts_table.drop()
        self._schedule_table.drop()
        self._exercises_table.drop()
        self._exercises_table.create()
        # Temporary old Schedule/Workouts shapes for intermediate data.
        self._cursor.execute("""--sql
            CREATE TABLE Schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL,
                exercise_id INTEGER NOT NULL,
                order_number INTEGER NOT NULL,
                UNIQUE(date, exercise_id),
                UNIQUE(date, order_number),
                FOREIGN KEY (exercise_id) REFERENCES Exercises(id)
            );
        """)
        self._cursor.execute("""--sql
            CREATE TABLE Workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_id INTEGER NOT NULL,
                feeling INTEGER CHECK(feeling BETWEEN 1 AND 5),
                local_order INTEGER,
                sets INTEGER CHECK(sets > 0),
                weight REAL,
                repetitions INTEGER CHECK(repetitions > 0),
                time INTEGER CHECK(time > 0),
                speed REAL CHECK(speed > 0),
                units TEXT CHECK(units IN ('kg', 'lbs', 'kph', 'mph') OR units IS NULL),
                CHECK(
                    (weight IS NOT NULL AND repetitions IS NOT NULL)
                    OR
                    (time IS NOT NULL AND speed IS NOT NULL)
                ),
                UNIQUE(schedule_id, local_order),
                FOREIGN KEY (schedule_id) REFERENCES Schedule(id)
            );
        """)

        for row in exercises:
            exercise_id, name, alias, target_muscle_group = row[:4]
            exercise_type, weight_type = self._infer_exercise_types(name)
            self._exercises_table.add_exercise(
                exercise_name=name,
                alias=alias or None,
                target_muscle_group=target_muscle_group or None,
                exercise_type=exercise_type,
                weight_type=weight_type,
                machine_settings=None,
                exercise_id=exercise_id,
            )

        for row in schedule:
            schedule_id, workout_date, exercise_id, order_number = row
            self._cursor.execute(
                "INSERT INTO Schedule (id, date, exercise_id, order_number) VALUES (?, ?, ?, ?);",
                (schedule_id, workout_date, exercise_id, order_number),
            )

        for row in workouts:
            self._cursor.execute(
                """INSERT INTO Workouts
                   (id, schedule_id, feeling, local_order, sets, weight, repetitions, time, speed, units)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                row,
            )
        self.commit()

    def _migrate_to_sessions_and_sets(self) -> None:
        old_schedule = []
        old_workouts = []
        if self._table_exists('Schedule'):
            old_schedule = self._cursor.execute("SELECT * FROM Schedule;").fetchall()
        if self._table_exists('Workouts'):
            old_workouts = self._cursor.execute("SELECT * FROM Workouts;").fetchall()

        schedule_has_date = self._table_exists('Schedule') and self._schedule_table.has_column('date')
        workouts_has_sets = self._table_exists('Workouts') and self._workouts_table.has_column('sets')

        workouts_by_schedule: dict[int, list[tuple]] = {}
        if workouts_has_sets:
            # Columns: id, schedule_id, feeling, local_order, sets, weight, repetitions, time, speed, units
            for row in old_workouts:
                workouts_by_schedule.setdefault(row[1], []).append(row)
        else:
            for row in old_workouts:
                workouts_by_schedule.setdefault(row[1], []).append(row)

        self._cursor.execute('PRAGMA foreign_keys = OFF;')
        self._workouts_table.drop()
        self._schedule_table.drop()
        if self._table_exists('Sessions'):
            self._sessions_table.drop()
        self._sessions_table.create()
        self._schedule_table.create()
        self._workouts_table.create()

        date_to_session: dict[str, int] = {}
        old_schedule_id_map: dict[int, int] = {}

        if schedule_has_date:
            for row in old_schedule:
                old_id, workout_date, exercise_id, order_number = row
                date_key = str(workout_date)
                if date_key not in date_to_session:
                    self._cursor.execute(
                        "INSERT INTO Sessions (date, status) VALUES (?, ?);",
                        (date_key, CLOSED),
                    )
                    date_to_session[date_key] = self._cursor.lastrowid
                session_id = date_to_session[date_key]
                self._cursor.execute(
                    """INSERT INTO Schedule (id, session_id, exercise_id, order_number)
                       VALUES (?, ?, ?, ?);""",
                    (old_id, session_id, exercise_id, order_number),
                )
                old_schedule_id_map[old_id] = old_id
        else:
            for row in old_schedule:
                old_id, session_id, exercise_id, order_number = row
                self._cursor.execute(
                    """INSERT INTO Schedule (id, session_id, exercise_id, order_number)
                       VALUES (?, ?, ?, ?);""",
                    (old_id, session_id, exercise_id, order_number),
                )
                old_schedule_id_map[old_id] = old_id

        for old_schedule_id, rows in workouts_by_schedule.items():
            if old_schedule_id not in old_schedule_id_map:
                continue
            schedule_id = old_schedule_id_map[old_schedule_id]
            expanded: list[tuple] = []
            if workouts_has_sets:
                for row in sorted(rows, key=lambda r: (r[3] if r[3] is not None else -1, r[0])):
                    (
                        _id,
                        _schedule_id,
                        feeling,
                        local_order,
                        sets,
                        weight,
                        repetitions,
                        time_val,
                        speed,
                        units,
                    ) = row
                    if local_order is None or local_order == -1:
                        count = sets or 1
                        for position in range(count):
                            expanded.append(
                                (feeling, position, weight, repetitions, time_val, speed, units)
                            )
                    else:
                        expanded.append(
                            (feeling, local_order, weight, repetitions, time_val, speed, units)
                        )
            else:
                for row in sorted(rows, key=lambda r: r[3]):
                    (
                        _id,
                        _schedule_id,
                        feeling,
                        position,
                        weight,
                        repetitions,
                        time_val,
                        speed,
                        units,
                    ) = row
                    expanded.append(
                        (feeling, position, weight, repetitions, time_val, speed, units)
                    )

            # Deduplicate positions if summary + detailed mixed oddly.
            by_position: dict[int, tuple] = {}
            for item in expanded:
                by_position[item[1]] = item
            for feeling, position, weight, repetitions, time_val, speed, units in sorted(
                by_position.values(), key=lambda x: x[1]
            ):
                self._cursor.execute(
                    """INSERT INTO Workouts
                       (schedule_id, feeling, position, weight, repetitions, time, speed, units)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
                    (schedule_id, feeling, position, weight, repetitions, time_val, speed, units),
                )

        self.commit()
        self._cursor.execute('PRAGMA foreign_keys = ON;')

    def clear(self) -> None:
        self._workouts_table.clear()
        self._schedule_table.clear()
        self._sessions_table.clear()
        self._exercises_table.clear()
        self.commit()

    def create(self) -> None:
        self._workouts_table.drop()
        self._schedule_table.drop()
        self._sessions_table.drop()
        self._exercises_table.drop()
        self._exercises_table.create()
        self._sessions_table.create()
        self._schedule_table.create()
        self._workouts_table.create()
        self.commit()

    def commit(self) -> None:
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    def get_columns(self) -> list[str]:
        if hasattr(self._cursor, 'description') and self._cursor.description:
            return [desc[0] for desc in self._cursor.description]
        return []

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

    def get_exercise(self, exercise_name: str, may_be_alias: bool = True) -> tuple | None:
        return self._exercises_table.get_exercise(exercise_name, may_be_alias)

    def get_exercise_by_id(self, exercise_id: int) -> tuple | None:
        return self._exercises_table.get_exercise_by_id(exercise_id)

    def get_exercise_id(self, exercise_name: str, may_be_alias: bool = True) -> int | None:
        return self._exercises_table.get_exercise_id(exercise_name, may_be_alias)

    def update_machine_settings(self, exercise_name: str, machine_settings: str | None) -> None:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        self._exercises_table.update_machine_settings(exercise[0], machine_settings)
        self.commit()

    def update_weight_step(self, exercise_name: str, weight_step: float) -> None:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        if exercise[4] == CARDIO:
            raise ValueError('Cardio exercises have no weight step')
        self._exercises_table.update_weight_step(exercise[0], weight_step)
        self.commit()

    # --- Sessions ---

    def open_session(self, workout_date: date | None = None) -> tuple:
        """
        Open today's session, continue an open one, or reopen a closed day.
        """
        workout_date = workout_date or date.today()
        open_session = self._sessions_table.get_open_session()

        # Prefer continuing an already open session when asking for "today".
        if (
            workout_date == date.today()
            and open_session is not None
            and open_session[1] != str(workout_date)
        ):
            return open_session

        existing = self._sessions_table.get_by_date(workout_date)
        if existing is not None:
            if existing[2] == CLOSED:
                if open_session is not None and open_session[0] != existing[0]:
                    self._sessions_table.set_status(open_session[0], CLOSED)
                self._sessions_table.set_status(existing[0], OPEN)
                self.commit()
                return self._sessions_table.get_by_id(existing[0])
            return existing

        if open_session is not None:
            self._sessions_table.set_status(open_session[0], CLOSED)

        session_id = self._sessions_table.add_session(workout_date, OPEN)
        self.commit()
        return self._sessions_table.get_by_id(session_id)

    def close_session(self, session_id: int | None = None) -> tuple:
        if session_id is None:
            session = self._sessions_table.get_open_session()
            if session is None:
                raise ValueError('No open session')
            session_id = session[0]
        session = self._sessions_table.get_by_id(session_id)
        if session is None:
            raise ValueError(f'No session with id {session_id}')
        self._sessions_table.set_status(session_id, CLOSED)
        self.commit()
        return self._sessions_table.get_by_id(session_id)

    def reopen_session(self, workout_date: date) -> tuple:
        session = self._sessions_table.get_by_date(workout_date)
        if session is None:
            raise ValueError(f'No session on {workout_date}')
        self._sessions_table.set_status(session[0], OPEN)
        self.commit()
        return self._sessions_table.get_by_id(session[0])

    def get_open_session(self) -> tuple | None:
        return self._sessions_table.get_open_session()

    def get_session_by_date(self, workout_date: date) -> tuple | None:
        return self._sessions_table.get_by_date(workout_date)

    # --- Sets ---

    def _resolve_schedule(
        self,
        session_id: int,
        exercise_name: str,
        order_number: int | None = None,
        create_if_missing: bool = True,
    ) -> tuple:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        exercise_id = exercise[0]

        schedule = self._schedule_table.get_by_session_and_exercise(session_id, exercise_id)
        if schedule is not None:
            return schedule, exercise

        if not create_if_missing:
            raise ValueError(f'Exercise "{exercise_name}" is not in this session')

        if order_number is None:
            order_number = self._schedule_table.next_order_number(session_id)
        schedule_id = self._schedule_table.add_schedule_record(
            session_id, exercise_id, order_number
        )
        schedule = (schedule_id, session_id, exercise_id, order_number)
        return schedule, exercise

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
    ) -> int:
        if session_id is None:
            if workout_date is None:
                session = self.open_session()
            else:
                session = self.open_session(workout_date)
            session_id = session[0]
        else:
            session = self._sessions_table.get_by_id(session_id)
            if session is None:
                raise ValueError(f'No session with id {session_id}')

        schedule, exercise = self._resolve_schedule(
            session_id, exercise_name, order_number=order_number
        )
        schedule_id = schedule[0]
        exercise_type = exercise[4]

        if units is None:
            units = 'kph' if exercise_type == CARDIO else 'kg'

        position = self._workouts_table.next_position(schedule_id)
        set_record = SetRecord(
            schedule_id=schedule_id,
            position=position,
            weight=weight,
            repetitions=repetitions,
            time=time,
            speed=speed,
            units=units,
            feeling=feeling,
        )
        set_id = self._workouts_table.add_set(set_record)
        self.commit()
        return set_id

    def add_workout(
        self,
        workout_date: date,
        exercise_name: str,
        order_number: int | None = None,
        sets: int = None,
        weight: float | list[float] = None,
        repetitions: int | list[int] = None,
        time: int | list[int] = None,
        speed: float | list[float] = None,
        units: str = None,
        feeling: int | list[int] = None,
    ) -> None:
        """
        Compatibility helper: expand batch input into individual sets.
        """
        session = self.open_session(workout_date)

        def as_list(value, count):
            if value is None:
                return [None] * count
            if isinstance(value, list):
                if len(value) == 1 and count > 1:
                    return value * count
                if len(value) != count:
                    raise ValueError(f'Expected {count} values, got {len(value)}')
                return value
            return [value] * count

        if sets is None:
            for candidate in (weight, repetitions, time, speed, feeling):
                if isinstance(candidate, list):
                    sets = len(candidate)
                    break
            if sets is None:
                sets = 1

        weights = as_list(weight, sets)
        reps = as_list(repetitions, sets)
        times = as_list(time, sets)
        speeds = as_list(speed, sets)
        feelings = as_list(feeling, sets)

        for i in range(sets):
            kwargs = {
                'exercise_name': exercise_name,
                'units': units,
                'feeling': feelings[i],
                'session_id': session[0],
                'order_number': order_number if i == 0 else None,
            }
            if weights[i] is not None and reps[i] is not None:
                kwargs['weight'] = weights[i]
                kwargs['repetitions'] = reps[i]
            else:
                kwargs['time'] = times[i]
                kwargs['speed'] = speeds[i]
            self.add_set(**kwargs)

    def update_last_set(
        self,
        exercise_name: str,
        session_id: int = None,
        weight: float = None,
        repetitions: int = None,
        time: int = None,
        speed: float = None,
        units: str = None,
        feeling: int = None,
    ) -> None:
        if session_id is None:
            session = self.get_open_session()
            if session is None:
                raise ValueError('No open session')
            session_id = session[0]

        schedule, exercise = self._resolve_schedule(
            session_id, exercise_name, create_if_missing=False
        )
        last = self._workouts_table.get_last_set(schedule[0])
        if last is None:
            raise ValueError(f'No sets for "{exercise_name}" in this session')

        set_id = last[0]
        current = {
            'weight': last[4],
            'repetitions': last[5],
            'time': last[6],
            'speed': last[7],
            'units': last[8] if units is None else units,
            'feeling': last[2] if feeling is None else feeling,
        }
        if weight is not None:
            current['weight'] = weight
        if repetitions is not None:
            current['repetitions'] = repetitions
        if time is not None:
            current['time'] = time
        if speed is not None:
            current['speed'] = speed

        exercise_type = exercise[4]
        if exercise_type == CARDIO:
            current['weight'] = None
            current['repetitions'] = None
        else:
            current['time'] = None
            current['speed'] = None

        self._workouts_table.update_set(set_id, **current)
        self.commit()

    def delete_last_set(self, exercise_name: str, session_id: int = None) -> None:
        if session_id is None:
            session = self.get_open_session()
            if session is None:
                raise ValueError('No open session')
            session_id = session[0]

        schedule, _exercise = self._resolve_schedule(
            session_id, exercise_name, create_if_missing=False
        )
        last = self._workouts_table.get_last_set(schedule[0])
        if last is None:
            raise ValueError(f'No sets for "{exercise_name}" in this session')
        self._workouts_table.delete_set(last[0])
        if self._workouts_table.count_sets(schedule[0]) == 0:
            self._schedule_table.delete_by_id(schedule[0])
        self.commit()

    def get_set(self, set_id: int) -> tuple | None:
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
            units=units if units is not None else row[8],
            feeling=feeling,
        )
        self.commit()

    def delete_set_by_id(self, set_id: int) -> None:
        row = self._workouts_table.get_set(set_id)
        if row is None:
            raise ValueError('Подход не найден')
        schedule_id = row[1]
        self._workouts_table.delete_set(set_id)
        if self._workouts_table.count_sets(schedule_id) == 0:
            self._schedule_table.delete_by_id(schedule_id)
        self.commit()

    def get_sets_for_exercise(
        self,
        exercise_name: str,
        session_id: int = None,
        workout_date: date = None,
    ) -> list[tuple]:
        if session_id is None:
            if workout_date is None:
                session = self.get_open_session()
            else:
                session = self.get_session_by_date(workout_date)
            if session is None:
                return []
            session_id = session[0]

        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        schedule = self._schedule_table.get_by_session_and_exercise(session_id, exercise[0])
        if schedule is None:
            return []
        return self._workouts_table.get_sets_by_schedule(schedule[0])

    def get_previous_sets(self, exercise_name: str, before_session_id: int | None = None) -> list[dict]:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')

        params: list = [exercise[0]]
        date_filter = ''
        if before_session_id is not None:
            before = self._sessions_table.get_by_id(before_session_id)
            if before is not None:
                date_filter = 'AND Sess.date < ?'
                params.append(before[1])

        self._cursor.execute(f"""--sql
            SELECT Sess.id, Sess.date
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
            previous_session[0], exercise[0]
        )
        if schedule is None:
            return []

        rows = self._workouts_table.get_sets_by_schedule(schedule[0])
        return [
            {
                'id': row[0],
                'feeling': row[2],
                'position': row[3],
                'weight': row[4],
                'repetitions': row[5],
                'time': row[6],
                'speed': row[7],
                'units': row[8],
            }
            for row in rows
        ]

    def get_suggestion(self, exercise_name: str, session_id: int | None = None) -> dict | None:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        previous = self.get_previous_sets(exercise_name, before_session_id=session_id)
        return suggest_next(
            previous_sets=previous,
            weight_type=exercise[5],
            weight_step=exercise[7],
        )

    def find_workout(self, workout_date: date, exercise_name: str) -> list[tuple]:
        exercise_id = self._exercises_table.get_exercise_id(exercise_name, may_be_alias=True)
        if exercise_id is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')

        session = self._sessions_table.get_by_date(workout_date)
        if session is None:
            return []

        self._cursor.execute("""--sql
            SELECT S.id, Sess.date, S.exercise_id, S.order_number,
                   W.id, W.feeling, W.position, W.weight, W.repetitions, W.time, W.speed, W.units
            FROM Schedule S
            JOIN Sessions Sess ON S.session_id = Sess.id
            JOIN Workouts W ON S.id = W.schedule_id
            WHERE Sess.date = ? AND S.exercise_id = ?
            ORDER BY W.position;
        """, (workout_date, exercise_id))
        return self._cursor.fetchall()

    def get_all_exercises(self) -> list[tuple]:
        return self._exercises_table.get_all_data()

    def get_all_schedule(self) -> list[tuple]:
        return self._schedule_table.get_all_data()

    def get_all_workouts(self) -> list[tuple]:
        return self._workouts_table.get_all_data()

    def get_all_sessions(self) -> list[tuple]:
        return self._sessions_table.get_all_data()

    def plot_weights(self, exercise_name: str, metric: str = 'last') -> None:
        exercise = self._exercises_table.get_exercise(exercise_name, may_be_alias=True)
        if exercise is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')
        if exercise[4] == CARDIO:
            raise ValueError(f'"{exercise_name}" is a cardio exercise and has no weight progression')

        canonical_name = exercise[1]
        weight_type = exercise[5]

        self._cursor.execute("""--sql
            SELECT Sess.date, W.weight, W.position
            FROM Workouts W
            JOIN Schedule S ON W.schedule_id = S.id
            JOIN Sessions Sess ON S.session_id = Sess.id
            JOIN Exercises E ON S.exercise_id = E.id
            WHERE E.name = ? AND W.weight IS NOT NULL
            ORDER BY Sess.date, W.position;
        """, (canonical_name,))

        date_weight: dict[str, list[float]] = {}
        for workout_date, weight, _position in self._cursor.fetchall():
            date_weight.setdefault(workout_date, []).append(weight)

        if not date_weight:
            raise ValueError(f'No weight data found for "{canonical_name}"')

        dates = []
        weights = []
        for workout_date in sorted(date_weight):
            values = date_weight[workout_date]
            dates.append(datetime.strptime(workout_date, '%Y-%m-%d'))
            if metric == 'avg':
                weights.append(sum(values) / len(values))
            elif metric == 'max':
                if weight_type == ASSISTED:
                    weights.append(min(values))
                else:
                    weights.append(max(values))
            else:
                weights.append(values[-1])

        plt.figure(figsize=(8, 5))
        plt.plot(dates, weights, marker='o')
        plt.gca().xaxis.set_major_formatter(DateFormatter('%Y-%m-%d'))
        plt.xticks(dates)

        labels = {
            'avg': 'Average weight',
            'max': 'Working max weight',
            'last': 'Last set weight',
        }
        metric_label = labels.get(metric, 'Last set weight')
        plt.xlabel('Date')
        plt.ylabel(metric_label)
        plt.title(f'{canonical_name} weight progression ({metric})')

        if weight_type == ASSISTED:
            plt.gca().invert_yaxis()
            plt.ylabel(f'{metric_label} (lower support = progress)')

        plt.grid(True)
        plt.show()

    def delete_exercise(self, exercise_name: str) -> None:
        exercise_id = self._exercises_table.get_exercise_id(exercise_name, may_be_alias=True)
        if exercise_id is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')

        for schedule_id in self._get_schedule_ids_by_exercise(exercise_id):
            self._workouts_table.delete_workouts_by_schedule(schedule_id)

        self._schedule_table.delete_schedule_by_exercise(exercise_id)
        self._exercises_table.delete_by_id(exercise_id)
        self.commit()

    def delete_workout(self, workout_date: date, exercise_name: str) -> None:
        exercise_id = self._exercises_table.get_exercise_id(exercise_name, may_be_alias=True)
        if exercise_id is None:
            raise ValueError(f'There is no "{exercise_name}" exercise')

        session = self._sessions_table.get_by_date(workout_date)
        if session is None:
            raise ValueError(f'No workout found for {exercise_name} on {workout_date}')

        schedule = self._schedule_table.get_by_session_and_exercise(session[0], exercise_id)
        if schedule is None:
            raise ValueError(f'No workout found for {exercise_name} on {workout_date}')

        self._workouts_table.delete_workouts_by_schedule(schedule[0])
        self._schedule_table.delete_by_id(schedule[0])
        self.commit()

    def delete_workout_by_date(self, workout_date: date) -> None:
        session = self._sessions_table.get_by_date(workout_date)
        if session is None:
            return

        schedule_rows = self._schedule_table.get_by_session(session[0])
        for schedule_id, *_rest in schedule_rows:
            self._workouts_table.delete_workouts_by_schedule(schedule_id)
        self._schedule_table.delete_schedule_by_session(session[0])
        self._sessions_table.delete_by_id(session[0])
        self.commit()

    def _get_schedule_ids_by_exercise(self, exercise_id: int) -> list[int]:
        self._cursor.execute(
            "SELECT id FROM Schedule WHERE exercise_id = ?;",
            (exercise_id,),
        )
        return [row[0] for row in self._cursor.fetchall()]

    def session_log(self, workout_date: date) -> list[dict]:
        """
        Exercises of a day with their sets, in workout order.
        """
        self._cursor.execute("""--sql
            SELECT E.id, E.name, E.alias, S.order_number,
                   W.id, W.position, W.weight, W.repetitions, W.time, W.speed, W.units, W.feeling
            FROM Sessions Sess
            JOIN Schedule S ON Sess.id = S.session_id
            JOIN Exercises E ON S.exercise_id = E.id
            LEFT JOIN Workouts W ON S.id = W.schedule_id
            WHERE Sess.date = ?
            ORDER BY S.order_number, W.position;
        """, (workout_date,))
        grouped: dict[int, dict] = {}
        order: list[int] = []
        for row in self._cursor.fetchall():
            exercise_id = row[0]
            if exercise_id not in grouped:
                grouped[exercise_id] = {
                    'exercise_id': exercise_id,
                    'name': row[1],
                    'alias': row[2],
                    'order': row[3],
                    'sets': [],
                }
                order.append(exercise_id)
            if row[4] is not None:
                grouped[exercise_id]['sets'].append({
                    'id': row[4],
                    'position': row[5],
                    'weight': row[6],
                    'repetitions': row[7],
                    'time': row[8],
                    'speed': row[9],
                    'units': row[10],
                    'feeling': row[11],
                })
        return [grouped[exercise_id] for exercise_id in order]

    def get_workouts_by_date(self, workout_date: date) -> list[tuple]:
        self._cursor.execute("""--sql
            SELECT S.id, E.name, S.order_number, W.id, W.position, W.weight, W.repetitions,
                   W.time, W.speed, W.units, W.feeling
            FROM Sessions Sess
            JOIN Schedule S ON Sess.id = S.session_id
            JOIN Exercises E ON S.exercise_id = E.id
            LEFT JOIN Workouts W ON S.id = W.schedule_id
            WHERE Sess.date = ?
            ORDER BY S.order_number, W.position;
        """, (workout_date,))
        return self._cursor.fetchall()

    def get_all_dates(self) -> list[date]:
        self._cursor.execute("""--sql
            SELECT date FROM Sessions ORDER BY date;
        """)
        return [datetime.strptime(row[0], '%Y-%m-%d').date() for row in self._cursor.fetchall()]
