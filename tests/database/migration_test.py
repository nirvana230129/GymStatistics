"""Upgrading a database created by the previous version of the bot."""

import sqlite3
from datetime import date

import pytest

from database.database import Database

OLD_SCHEMA = """
CREATE TABLE Exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    alias TEXT UNIQUE,
    target_muscle_group TEXT,
    type TEXT NOT NULL CHECK(type IN ('strength', 'cardio')),
    weight_type TEXT CHECK(weight_type IN ('normal', 'assisted') OR weight_type IS NULL),
    machine_settings TEXT, weight_step REAL CHECK(weight_step IS NULL OR weight_step > 0),
    CHECK(
        (type = 'strength' AND weight_type IN ('normal', 'assisted'))
        OR
        (type = 'cardio' AND weight_type IS NULL)
    )
);
CREATE TABLE Sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date DATE NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK(status IN ('open', 'closed'))
);
CREATE TABLE Schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    exercise_id INTEGER NOT NULL,
    order_number INTEGER NOT NULL,
    UNIQUE(session_id, exercise_id),
    UNIQUE(session_id, order_number),
    FOREIGN KEY (session_id) REFERENCES Sessions(id),
    FOREIGN KEY (exercise_id) REFERENCES Exercises(id)
);
CREATE TABLE Workouts (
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
    CHECK((weight IS NOT NULL AND repetitions IS NOT NULL) OR (time IS NOT NULL AND speed IS NOT NULL)),
    UNIQUE(schedule_id, position),
    FOREIGN KEY (schedule_id) REFERENCES Schedule(id)
);
"""

EXERCISES = [
    (1, 'Wide Pull Up', 'Подтягивания широкие', 'Back', 'strength', 'assisted'),
    (2, 'Neutral Pull Up', 'Подтягивания узкие', 'Arms (Biceps)', 'strength', 'assisted'),
    (3, 'Treadmill', 'Дорожка', 'Legs', 'cardio', None),
    (4, 'Deltoid Machine', 'Дельта', 'Shoulders', 'strength', 'normal'),
    (5, 'Barbell Curl', 'Хабибцепц', 'Arms (Biceps)', 'strength', 'normal'),
    (6, 'Гиперэкстензия', None, 'Back', 'strength', 'normal'),
    (7, 'Leg Extension', 'Ноги снизу вверх', 'Legs (Quadriceps)', 'strength', 'normal'),
]


@pytest.fixture
def old_db_path(tmp_path):
    path = tmp_path / 'old.db'
    connection = sqlite3.connect(path)
    connection.executescript(OLD_SCHEMA)
    for row in EXERCISES:
        connection.execute(
            'INSERT INTO Exercises (id, name, alias, target_muscle_group, type, weight_type, weight_step) '
            'VALUES (?, ?, ?, ?, ?, ?, ?);',
            (*row, 2.5 if row[4] == 'strength' else None),
        )
    connection.execute("INSERT INTO Sessions (id, date, status) VALUES (1, '2026-01-01', 'closed');")
    for schedule_id, exercise_id in ((1, 1), (2, 2)):
        connection.execute(
            'INSERT INTO Schedule (id, session_id, exercise_id, order_number) VALUES (?, 1, ?, ?);',
            (schedule_id, exercise_id, schedule_id - 1),
        )
    connection.execute(
        'INSERT INTO Workouts (schedule_id, position, weight, repetitions, feeling, units) '
        "VALUES (1, 0, 7.0, 8, 3, 'kg');"
    )
    connection.execute(
        'INSERT INTO Workouts (schedule_id, position, weight, repetitions, feeling, units) '
        "VALUES (2, 0, 0.0, 3, 3, 'kg');"
    )
    connection.commit()
    connection.close()
    return path


def _by_name(db):
    return {item.name: item for item in db.get_all_exercises()}


def test_old_database_is_upgraded_in_place(old_db_path):
    db = Database(str(old_db_path))
    try:
        items = _by_name(db)

        assert set(items) == {
            'Wide Pull Up', 'Neutral Grip Pull Up', 'Treadmill', 'Seated Machine Row',
            'Standing Barbell Curl', 'Hyperextension', 'Leg Extension',
        }
        assert items['Wide Pull Up'].target_muscle_group == 'Спина'
        assert items['Treadmill'].target_muscle_group == 'Кардио'
        assert items['Seated Machine Row'].target_muscle_group == 'Спина'  # was "Shoulders"
        assert items['Standing Barbell Curl'].target_muscle_group == 'Бицепс'
        assert items['Leg Extension'].target_muscle_group == 'Квадрицепс'
        assert items['Hyperextension'].alias == 'Гиперэкстензия'
    finally:
        db.close()


def test_neutral_pull_ups_end_up_assisted_like_the_wide_ones(old_db_path):
    db = Database(str(old_db_path))
    try:
        items = _by_name(db)
        assert items['Neutral Grip Pull Up'].weight_type == 'assisted'
        assert items['Neutral Grip Pull Up'].weight_step == 2.5
        assert items['Wide Pull Up'].weight_type == 'assisted'
    finally:
        db.close()


def test_history_survives_the_rebuild(old_db_path):
    db = Database(str(old_db_path))
    try:
        log = db.session_log(date(2026, 1, 1))
        assert [entry['name'] for entry in log] == ['Wide Pull Up', 'Neutral Grip Pull Up']
        assert log[0]['sets'][0]['weight'] == 7.0
        assert db._connection.execute('PRAGMA foreign_key_check;').fetchall() == []
        assert db._connection.execute('PRAGMA foreign_keys;').fetchone()[0] == 1
    finally:
        db.close()


def test_bodyweight_is_accepted_after_upgrade(old_db_path):
    db = Database(str(old_db_path))
    try:
        db.add_exercise('Dips', weight_type='bodyweight')
        assert db.get_exercise('Dips').weight_type == 'bodyweight'
    finally:
        db.close()


def test_a_safety_copy_is_written_and_reopening_is_a_no_op(old_db_path):
    Database(str(old_db_path)).close()
    copy = old_db_path.with_name('old.db.bak_premigration')
    assert copy.exists()

    before = sqlite3.connect(old_db_path).execute('SELECT COUNT(*) FROM Exercises;').fetchone()
    db = Database(str(old_db_path))
    try:
        assert len(db.get_all_exercises()) == before[0]
        assert 'Neutral Grip Pull Up' in _by_name(db)
    finally:
        db.close()


def test_fresh_database_gets_the_current_schema(db):
    assert db._connection.execute('PRAGMA user_version;').fetchone()[0] == 2
    db.add_exercise('Dips', weight_type='bodyweight')
    assert db.get_exercise('Dips').archived == 0
