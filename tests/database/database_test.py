from datetime import date

import pytest
import sqlite3

from src.database.database import Database
from src.database.tables.exercises import STRENGTH, NORMAL, ASSISTED, DEFAULT_WEIGHT_STEP
from src.database.tables.sessions import OPEN, CLOSED


class TestDatabase:
    def test_create(self, db):
        db.create()
        assert db.get_all_exercises() == []

    def test_add_exercise(self, db):
        db.add_exercise(
            exercise_name='A',
            alias='a',
            target_muscle_group='z',
            exercise_type=STRENGTH,
            weight_type=NORMAL,
            machine_settings='seat: 4',
        )
        db.add_exercise(exercise_name='B', alias='b')
        db.add_exercise(exercise_name='C')

        with pytest.raises(sqlite3.IntegrityError):
            db.add_exercise(exercise_name='A', alias='c')
        with pytest.raises(sqlite3.IntegrityError):
            db.add_exercise(exercise_name='D', alias='a')

        row = db.get_exercise('A')
        assert row[7] == DEFAULT_WEIGHT_STEP

    def test_add_set_without_known_count(self, db):
        db.add_exercise('A')
        session = db.open_session(date(2025, 3, 27))
        db.add_set('A', weight=40, repetitions=10, feeling=4, session_id=session[0])
        db.add_set('A', weight=42.5, repetitions=8, feeling=3, session_id=session[0])
        db.add_set('A', weight=45, repetitions=8, feeling=3, session_id=session[0])

        sets = db.get_sets_for_exercise('A', session_id=session[0])
        assert len(sets) == 3
        assert [row[4] for row in sets] == [40.0, 42.5, 45.0]
        assert [row[2] for row in sets] == [4, 3, 3]
        assert [row[3] for row in sets] == [0, 1, 2]

    def test_add_workout_expands_to_sets(self, db):
        db.add_exercise('A')
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='A',
            order_number=0,
            sets=3,
            weight=[40, 42.5, 45],
            repetitions=[10, 8, 8],
            feeling=[4, 3, 3],
        )
        workouts = db.get_all_workouts()
        assert len(workouts) == 3
        assert [row[4] for row in workouts] == [40.0, 42.5, 45.0]
        assert [row[2] for row in workouts] == [4, 3, 3]

    def test_update_and_delete_last_set(self, db):
        db.add_exercise('A')
        session = db.open_session(date(2025, 3, 27))
        db.add_set('A', weight=40, repetitions=10, feeling=4, session_id=session[0])
        db.add_set('A', weight=42.5, repetitions=8, feeling=3, session_id=session[0])

        db.update_last_set('A', session_id=session[0], weight=45, feeling=2)
        last = db.get_sets_for_exercise('A', session_id=session[0])[-1]
        assert last[4] == 45.0
        assert last[2] == 2

        db.delete_last_set('A', session_id=session[0])
        sets = db.get_sets_for_exercise('A', session_id=session[0])
        assert len(sets) == 1
        assert sets[0][4] == 40.0

    def test_session_open_close_reopen(self, db):
        session = db.open_session(date(2025, 3, 27))
        assert session[2] == OPEN
        closed = db.close_session(session[0])
        assert closed[2] == CLOSED
        reopened = db.reopen_session(date(2025, 3, 27))
        assert reopened[2] == OPEN
        assert reopened[0] == session[0]

    def test_find_workout(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='A',
            order_number=0,
            weight=45,
            repetitions=10,
            feeling=3,
        )
        db.close_session()

        found = db.find_workout(date(2025, 3, 27), 'A')
        assert len(found) == 1
        assert found[0][7] == 45.0
        assert db.find_workout(date(2000, 1, 1), 'B') == []
        assert db.find_workout(date(2025, 3, 27), 'B') == []
        with pytest.raises(ValueError):
            db.find_workout(date(2025, 3, 27), 'C')

    def test_suggestion_normal_and_assisted(self, db):
        db.add_exercise('Press', weight_type=NORMAL, weight_step=2.5)
        db.add_exercise('Pull', weight_type=ASSISTED, weight_step=2.5)

        db.add_workout(
            workout_date=date(2025, 3, 1),
            exercise_name='Press',
            order_number=0,
            weight=[40, 40],
            repetitions=[10, 10],
            feeling=[5, 4],
        )
        db.close_session()
        suggestion = db.get_suggestion('Press')
        assert suggestion['weight'] == 42.5
        assert suggestion['repetitions'] == 10

        db.add_workout(
            workout_date=date(2025, 3, 2),
            exercise_name='Pull',
            order_number=0,
            weight=[20, 20],
            repetitions=[8, 8],
            feeling=[5, 5],
        )
        db.close_session()
        assisted = db.get_suggestion('Pull')
        assert assisted['weight'] == 17.5

        db.add_workout(
            workout_date=date(2025, 3, 3),
            exercise_name='Press',
            order_number=0,
            weight=[42.5],
            repetitions=[8],
            feeling=[1],
        )
        db.close_session()
        hard = db.get_suggestion('Press')
        assert hard['weight'] == 40.0

    def test_delete_exercise_cascades(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='A',
            order_number=0,
            weight=45,
            repetitions=10,
            feeling=3,
        )
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='B',
            order_number=1,
            weight=45,
            repetitions=10,
            feeling=3,
        )
        db.delete_exercise('A')
        assert [row[1] for row in db.get_all_exercises()] == ['B']
        assert len(db.get_all_workouts()) == 1

    def test_delete_workout_and_by_date(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='A',
            order_number=0,
            weight=45,
            repetitions=10,
            feeling=3,
        )
        db.add_workout(
            workout_date=date(2025, 3, 27),
            exercise_name='B',
            order_number=1,
            weight=45,
            repetitions=10,
            feeling=3,
        )
        db.add_workout(
            workout_date=date(2025, 6, 27),
            exercise_name='A',
            order_number=0,
            weight=45,
            repetitions=10,
            feeling=3,
        )

        db.delete_workout(date(2025, 3, 27), 'A')
        assert len(db.get_workouts_by_date(date(2025, 3, 27))) == 1

        db.delete_workout_by_date(date(2025, 3, 27))
        assert db.get_workouts_by_date(date(2025, 3, 27)) == []
        assert len(db.get_workouts_by_date(date(2025, 6, 27))) == 1

    def test_update_machine_settings_and_weight_step(self, db):
        db.add_exercise('A')
        db.update_machine_settings('A', 'seat: 7')
        db.update_weight_step('A', 5.0)
        row = db.get_exercise('A')
        assert row[6] == 'seat: 7'
        assert row[7] == 5.0


class TestMigration:
    def test_expands_summary_rows(self, tmp_path):
        db_path = tmp_path / 'legacy.db'
        connection = sqlite3.connect(db_path)
        cursor = connection.cursor()
        cursor.execute("""
            CREATE TABLE Exercises (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                alias TEXT UNIQUE,
                target_muscle_group TEXT,
                type TEXT NOT NULL CHECK(type IN ('strength', 'cardio')),
                weight_type TEXT CHECK(weight_type IN ('normal', 'assisted') OR weight_type IS NULL),
                machine_settings TEXT
            );
        """)
        cursor.execute("""
            CREATE TABLE Schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL,
                exercise_id INTEGER NOT NULL,
                order_number INTEGER NOT NULL
            );
        """)
        cursor.execute("""
            CREATE TABLE Workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_id INTEGER NOT NULL,
                feeling INTEGER,
                local_order INTEGER,
                sets INTEGER,
                weight REAL,
                repetitions INTEGER,
                time INTEGER,
                speed REAL,
                units TEXT
            );
        """)
        cursor.execute(
            "INSERT INTO Exercises (id, name, alias, target_muscle_group, type, weight_type, machine_settings) "
            "VALUES (1, 'A', NULL, NULL, 'strength', 'normal', NULL);"
        )
        cursor.execute(
            "INSERT INTO Schedule (id, date, exercise_id, order_number) VALUES (1, '2025-02-25', 1, 0);"
        )
        cursor.execute(
            "INSERT INTO Workouts "
            "(id, schedule_id, feeling, local_order, sets, weight, repetitions, time, speed, units) "
            "VALUES (1, 1, 4, -1, 3, 40.0, 10, NULL, NULL, 'kg');"
        )
        connection.commit()
        connection.close()

        db = Database(str(db_path))
        workouts = db.get_all_workouts()
        assert len(workouts) == 3
        assert [row[3] for row in workouts] == [0, 1, 2]
        assert all(row[4] == 40.0 for row in workouts)
        assert all(row[2] == 4 for row in workouts)
        sessions = db.get_all_sessions()
        assert len(sessions) == 1
        assert sessions[0][1] == '2025-02-25'
        assert sessions[0][2] == CLOSED
        exercise = db.get_exercise('A')
        assert exercise[7] == DEFAULT_WEIGHT_STEP
        db.close()
