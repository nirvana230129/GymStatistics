"""Schema and data migrations. Everything here is idempotent and safe on a fresh database."""

from __future__ import annotations

import sqlite3

from catalog import CARDIO_GROUP, LEGACY_GROUPS


# Real exercise names confirmed by the user (old name -> fixes). A fix is skipped when the
# old name is gone or the new name is already taken, so reruns and fresh databases are no-ops.
EXERCISE_FIXES: dict[str, dict] = {
    'Barbell Curl': {'name': 'Standing Barbell Curl', 'group': 'Бицепс'},
    'Deltoid Machine': {'name': 'Seated Machine Row', 'group': 'Спина'},
    'Neutral Pull Up': {'name': 'Neutral Grip Pull Up', 'group': 'Спина'},
    'Гиперэкстензия': {'name': 'Hyperextension', 'alias': 'Гиперэкстензия'},
}


def needs_exercises_rebuild(connection: sqlite3.Connection) -> bool:
    """The CHECK constraints must allow the 'bodyweight' weight type."""
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Exercises';"
    ).fetchone()
    return bool(row) and 'bodyweight' not in (row[0] or '')


def rebuild_exercises(connection: sqlite3.Connection, create_sql: str) -> None:
    """
    SQLite cannot alter a CHECK constraint, so copy the table (documented 12-step recipe).

    ``create_sql`` creates ``Exercises`` under the name ``Exercises_new``.
    """
    old_columns = [row[1] for row in connection.execute('PRAGMA table_info(Exercises);')]
    copied = [
        column for column in (
            'id', 'name', 'alias', 'target_muscle_group', 'type', 'weight_type',
            'machine_settings', 'weight_step', 'archived', 'bar_weight', 'cardio_kind',
        ) if column in old_columns
    ]
    column_list = ', '.join(copied)

    connection.commit()
    connection.execute('PRAGMA foreign_keys = OFF;')
    try:
        connection.execute('BEGIN;')
        connection.execute(create_sql)
        connection.execute(
            f'INSERT INTO Exercises_new ({column_list}) SELECT {column_list} FROM Exercises;'
        )
        connection.execute('DROP TABLE Exercises;')
        connection.execute('ALTER TABLE Exercises_new RENAME TO Exercises;')
        problems = connection.execute('PRAGMA foreign_key_check;').fetchall()
        if problems:
            raise sqlite3.IntegrityError(f'Foreign key check failed after rebuild: {problems[:3]}')
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute('PRAGMA foreign_keys = ON;')


def _all_weights_zero(connection: sqlite3.Connection, exercise_id: int) -> bool:
    row = connection.execute("""
        SELECT COUNT(*), COALESCE(MAX(ABS(W.weight)), 0)
        FROM Workouts W JOIN Schedule S ON W.schedule_id = S.id
        WHERE S.exercise_id = ?;
    """, (exercise_id,)).fetchone()
    return row[1] == 0


DATA_VERSION = 4

BAR_CURL = 'Standing Barbell Curl'
BAR_WEIGHT = 7.5
BAR_PLATE_STEP = 1.25
BIKE_OLD_NAME = 'Велотренажер'
BIKE_NAME = 'Stationary Bike'


def needs_workouts_rebuild(connection: sqlite3.Connection) -> bool:
    """Bike stages are stored without a speed, which the old CHECK rejects."""
    columns = [row[1] for row in connection.execute('PRAGMA table_info(Workouts);')]
    return bool(columns) and 'level' not in columns


def rebuild_workouts(connection: sqlite3.Connection, create_sql: str) -> None:
    """Copy Workouts into a table whose CHECK also accepts bike stages."""
    old_columns = [row[1] for row in connection.execute('PRAGMA table_info(Workouts);')]
    copied = [
        column for column in (
            'id', 'schedule_id', 'feeling', 'position', 'weight', 'repetitions',
            'time', 'speed', 'units', 'created_at', 'level', 'rpm_min', 'rpm_max',
        ) if column in old_columns
    ]
    column_list = ', '.join(copied)
    connection.commit()
    connection.execute('PRAGMA foreign_keys = OFF;')
    try:
        connection.execute('BEGIN;')
        connection.execute(create_sql)
        connection.execute(
            f'INSERT INTO Workouts_new ({column_list}) SELECT {column_list} FROM Workouts;'
        )
        connection.execute('DROP TABLE Workouts;')
        connection.execute('ALTER TABLE Workouts_new RENAME TO Workouts;')
        problems = connection.execute('PRAGMA foreign_key_check;').fetchall()
        if problems:
            raise sqlite3.IntegrityError(f'Foreign key check failed after rebuild: {problems[:3]}')
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute('PRAGMA foreign_keys = ON;')


def migrate_data(connection: sqlite3.Connection, from_version: int = 0) -> None:
    """Bring the data to ``DATA_VERSION`` starting from the stored version."""
    if from_version < 1:
        _migrate_v1(connection)
    if from_version < 2:
        _migrate_v2(connection)
    if from_version < 3:
        _migrate_v3(connection)
    if from_version < 4:
        _migrate_v4(connection)


def _migrate_v4(connection: sqlite3.Connection) -> None:
    """Bike named like the others; the curl bar is 7.5 kg, history stored one side's plates."""
    connection.execute(
        "UPDATE Exercises SET cardio_kind = 'treadmill' "
        "WHERE type = 'cardio' AND cardio_kind IS NULL;"
    )
    taken = connection.execute(
        'SELECT 1 FROM Exercises WHERE name = ?;', (BIKE_NAME,)
    ).fetchone()
    if not taken:
        connection.execute(
            """UPDATE Exercises
               SET name = ?, alias = COALESCE(alias, ?), cardio_kind = 'bike',
                   target_muscle_group = COALESCE(target_muscle_group, 'Кардио')
               WHERE name = ?;""",
            (BIKE_NAME, BIKE_OLD_NAME, BIKE_OLD_NAME),
        )
    connection.execute(
        "UPDATE Exercises SET cardio_kind = 'bike' WHERE name = ?;", (BIKE_NAME,)
    )

    row = connection.execute(
        'SELECT id, bar_weight FROM Exercises WHERE name = ?;', (BAR_CURL,)
    ).fetchone()
    if row is None or row[1] is not None:
        return
    exercise_id = row[0]
    connection.execute(
        'UPDATE Exercises SET bar_weight = ?, weight_step = ? WHERE id = ?;',
        (BAR_WEIGHT, BAR_PLATE_STEP, exercise_id),
    )
    connection.execute(
        """UPDATE Workouts SET weight = ? + 2 * weight
           WHERE schedule_id IN (SELECT id FROM Schedule WHERE exercise_id = ?)
             AND weight IS NOT NULL;""",
        (BAR_WEIGHT, exercise_id),
    )


def _migrate_v3(connection: sqlite3.Connection) -> None:
    """A starter template from the machines of the last workouts, in the usual order."""
    if connection.execute('SELECT COUNT(*) FROM Templates;').fetchone()[0]:
        return
    rows = connection.execute("""
        SELECT E.id FROM Exercises E
        WHERE E.archived = 0 AND E.id IN (
            SELECT exercise_id FROM Schedule WHERE session_id IN
                (SELECT id FROM Sessions ORDER BY date DESC LIMIT 5)
        )
        ORDER BY (SELECT AVG(order_number) FROM Schedule WHERE exercise_id = E.id), E.id;
    """).fetchall()
    if not rows:
        return
    connection.execute("INSERT INTO Templates (name, position) VALUES ('Полная тренировка', 1);")
    template_id = connection.execute('SELECT last_insert_rowid();').fetchone()[0]
    for position, (exercise_id,) in enumerate(rows, 1):
        connection.execute(
            'INSERT INTO TemplateItems (template_id, exercise_id, position) VALUES (?, ?, ?);',
            (template_id, exercise_id, position),
        )


def _migrate_v2(connection: sqlite3.Connection) -> None:
    """The support of the neutral-grip pull-up is a relief like on the wide one: assisted."""
    connection.execute(
        """UPDATE Exercises
           SET weight_type = 'assisted', weight_step = COALESCE(weight_step, 2.5)
           WHERE name = 'Neutral Grip Pull Up' AND weight_type = 'bodyweight';"""
    )


def _migrate_v1(connection: sqlite3.Connection) -> None:
    """Russian muscle groups, real exercise names, bodyweight pull-ups."""
    rows = connection.execute(
        'SELECT id, name, alias, target_muscle_group, type, weight_type FROM Exercises;'
    ).fetchall()
    taken = {row[1] for row in rows}

    for exercise_id, name, alias, group, kind, weight_type in rows:
        new_group = group
        legacy = LEGACY_GROUPS.get((group or '').strip().casefold())
        if kind == 'cardio' and (group is None or legacy is not None):
            new_group = CARDIO_GROUP
        elif legacy is not None:
            new_group = legacy

        fix = EXERCISE_FIXES.get(name, {})
        new_name = name
        if fix.get('name') and fix['name'] not in taken:
            new_name = fix['name']
        if fix.get('group'):
            new_group = fix['group']
        new_alias = alias if alias else fix.get('alias')

        new_weight_type = weight_type
        # Pull-ups logged with an assistance weight of 0 are plain bodyweight reps.
        if (
            fix.get('name') == 'Neutral Grip Pull Up'
            and weight_type == 'assisted'
            and _all_weights_zero(connection, exercise_id)
        ):
            new_weight_type = 'bodyweight'

        connection.execute(
            """UPDATE Exercises
               SET name = ?, alias = ?, target_muscle_group = ?, weight_type = ?,
                   weight_step = CASE WHEN ? = 'bodyweight' THEN NULL ELSE weight_step END
               WHERE id = ?;""",
            (new_name, new_alias, new_group, new_weight_type, new_weight_type, exercise_id),
        )
        if new_name != name:
            taken.discard(name)
            taken.add(new_name)
