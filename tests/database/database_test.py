from datetime import date, datetime, timedelta

import pytest
import sqlite3

from conftest import log_sets
from database.database import Database
from database.models import Exercise, SetRow
from database.tables.exercises import ASSISTED, DEFAULT_WEIGHT_STEP, NORMAL, STRENGTH
from database.tables.sessions import CLOSED, OPEN


class TestExercises:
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
        assert isinstance(row, Exercise)
        assert row.weight_step == DEFAULT_WEIGHT_STEP
        assert row.label == 'A (a)'
        assert db.get_exercise('C').label == 'C'
        assert row[7] == DEFAULT_WEIGHT_STEP  # tuple indexing still works

    def test_muscle_groups_are_distinct_and_sorted(self, db):
        db.add_exercise('A', target_muscle_group='Спина')
        db.add_exercise('B', target_muscle_group='Грудь')
        db.add_exercise('C', target_muscle_group='Спина')
        db.add_exercise('D')
        assert db.get_muscle_groups() == ['Грудь', 'Спина']

    def test_update_machine_settings_and_weight_step(self, db):
        db.add_exercise('A')
        db.update_machine_settings('A', 'seat: 7')
        db.update_weight_step('A', 5.0)
        row = db.get_exercise('A')
        assert row.machine_settings == 'seat: 7'
        assert row.weight_step == 5.0

    def test_delete_exercise_cascades(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        log_sets(db, date(2025, 3, 27), 'A', [(45, 10, 3)], close=False)
        log_sets(db, date(2025, 3, 27), 'B', [(45, 10, 3)])
        db.delete_exercise('A')
        assert [row.name for row in db.get_all_exercises()] == ['B']
        assert len(db.get_all_workouts()) == 1


class TestSets:
    def test_add_set_without_known_count(self, db):
        db.add_exercise('A')
        session = db.open_session(date(2025, 3, 27))
        db.add_set('A', weight=40, repetitions=10, feeling=4, session_id=session.id)
        db.add_set('A', weight=42.5, repetitions=8, feeling=3, session_id=session.id)
        db.add_set('A', weight=45, repetitions=8, feeling=3, session_id=session.id)

        sets = db.get_sets_for_exercise('A', session_id=session.id)
        assert all(isinstance(row, SetRow) for row in sets)
        assert [row.weight for row in sets] == [40.0, 42.5, 45.0]
        assert [row.feeling for row in sets] == [4, 3, 3]
        assert [row.position for row in sets] == [0, 1, 2]

    def test_sets_get_a_timestamp(self, db):
        db.add_exercise('A')
        session = db.open_session(date.today())
        db.add_set('A', weight=40, repetitions=10, session_id=session.id)
        db.add_set('A', weight=40, repetitions=10, session_id=session.id, created_at='2025-03-27 10:00:00')

        first, second = db.get_sets_for_exercise('A', session_id=session.id)
        assert datetime.fromisoformat(first.created_at).date() == datetime.now().date()
        assert second.created_at == '2025-03-27 10:00:00'
        assert db.last_set_time(session.id) >= datetime.fromisoformat(second.created_at)

    def test_sets_of_a_backdated_workout_have_no_clock_time(self, db):
        db.add_exercise('A')
        session = db.open_session(date.today() - timedelta(days=2))
        db.add_set('A', weight=40, repetitions=10, session_id=session.id)

        assert db.get_sets_for_exercise('A', session_id=session.id)[0].created_at is None
        assert db.last_set_time(session.id) is None

    def test_last_set_time_is_none_without_sets(self, db):
        session = db.open_session(date(2025, 3, 27))
        assert db.last_set_time(session.id) is None

    def test_update_and_delete_set_by_id(self, db):
        db.add_exercise('A')
        session = db.open_session(date(2025, 3, 27))
        db.add_set('A', weight=40, repetitions=10, feeling=4, session_id=session.id)
        last_id = db.add_set('A', weight=42.5, repetitions=8, feeling=3, session_id=session.id)

        db.update_set_by_id(last_id, weight=45, repetitions=8, feeling=2)
        last = db.get_set(last_id)
        assert (last.weight, last.feeling, last.units) == (45.0, 2, 'kg')

        db.delete_set_by_id(last_id)
        assert [row.weight for row in db.get_sets_for_exercise('A', session_id=session.id)] == [40.0]
        with pytest.raises(ValueError):
            db.delete_set_by_id(last_id)

    def test_deleting_the_last_set_removes_the_exercise_from_the_day(self, db):
        db.add_exercise('A')
        session = db.open_session(date(2025, 3, 27))
        set_id = db.add_set('A', weight=40, repetitions=10, session_id=session.id)
        db.delete_set_by_id(set_id)
        assert db.session_log(date(2025, 3, 27)) == []

    def test_add_set_to_unknown_session_fails(self, db):
        db.add_exercise('A')
        with pytest.raises(ValueError):
            db.add_set('A', weight=40, repetitions=10, session_id=999)


class TestSessions:
    def test_open_close_and_reopen_by_adding_for_the_day(self, db):
        session = db.open_session(date(2025, 3, 27))
        assert session.status == OPEN
        assert db.close_session(session.id).status == CLOSED
        reopened = db.open_session(date(2025, 3, 27))
        assert reopened.status == OPEN
        assert reopened.id == session.id

    def test_only_one_session_is_open(self, db):
        first = db.open_session(date(2025, 3, 1))
        second = db.open_session(date(2025, 3, 2))
        assert db.get_session_by_id(first.id).status == CLOSED
        assert db.get_open_session().id == second.id

    def test_delete_session_removes_everything_of_the_day(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        log_sets(db, date(2025, 3, 27), 'A', [(45, 10, 3)], close=False)
        log_sets(db, date(2025, 3, 27), 'B', [(45, 10, 3)])
        log_sets(db, date(2025, 6, 27), 'A', [(45, 10, 3)])

        db.delete_workout_by_date(date(2025, 3, 27))
        assert db.session_log(date(2025, 3, 27)) == []
        assert len(db.session_log(date(2025, 6, 27))) == 1
        assert db.get_all_dates() == [date(2025, 6, 27)]

    def test_delete_workout_of_one_exercise(self, db):
        db.add_exercise('A')
        db.add_exercise('B')
        log_sets(db, date(2025, 3, 27), 'A', [(45, 10, 3)], close=False)
        log_sets(db, date(2025, 3, 27), 'B', [(45, 10, 3)])
        db.delete_workout(date(2025, 3, 27), 'A')
        assert [entry['name'] for entry in db.session_log(date(2025, 3, 27))] == ['B']
        with pytest.raises(ValueError):
            db.delete_workout(date(2025, 3, 27), 'A')


class TestReports:
    def test_session_log_carries_types_for_summaries(self, db):
        db.add_exercise('Pull', weight_type=ASSISTED)
        log_sets(db, date.today(), 'Pull', [(14, 8, 4)])
        entry = db.session_log(date.today())[0]
        assert entry['type'] == STRENGTH
        assert entry['weight_type'] == ASSISTED
        assert entry['sets'][0]['created_at']

    def test_exercise_history_groups_by_day(self, db):
        db.add_exercise('A')
        exercise_id = db.get_exercise('A').id
        log_sets(db, date(2025, 3, 1), 'A', [(40, 10, 3), (42.5, 8, 2)])
        log_sets(db, date(2025, 3, 8), 'A', [(42.5, 10, 4)])
        history = db.exercise_history(exercise_id)
        assert [day for day, _ in history] == ['2025-03-01', '2025-03-08']
        assert [row.weight for row in history[0][1]] == [40.0, 42.5]

    def test_suggestion_normal_and_assisted(self, db):
        db.add_exercise('Press', weight_type=NORMAL, weight_step=2.5)
        db.add_exercise('Pull', weight_type=ASSISTED, weight_step=2.5)

        log_sets(db, date(2025, 3, 1), 'Press', [(40, 10, 5), (40, 10, 4)])
        assert db.get_suggestion('Press')['weight'] == 42.5
        assert db.get_suggestion('Press')['repetitions'] == 10

        log_sets(db, date(2025, 3, 2), 'Pull', [(20, 8, 5), (20, 8, 5)])
        assert db.get_suggestion('Pull')['weight'] == 17.5

        log_sets(db, date(2025, 3, 3), 'Press', [(42.5, 8, 1)])
        assert db.get_suggestion('Press')['weight'] == 40.0

    def test_suggestion_ignores_the_open_session_and_future_days(self, db):
        db.add_exercise('Press')
        log_sets(db, date(2025, 3, 1), 'Press', [(40, 10, 5)])
        today = log_sets(db, date(2025, 3, 8), 'Press', [(42.5, 10, 3)], close=False)
        assert db.get_suggestion('Press', session_id=today.id)['weight'] == 42.5


class TestBackup:
    def test_backup_to_makes_a_readable_copy(self, db, tmp_path):
        db.add_exercise('A')
        log_sets(db, date(2025, 3, 27), 'A', [(45, 10, 3)])
        target = tmp_path / 'copy.db'
        db.backup_to(target)

        copy = Database(str(target))
        try:
            assert [row.name for row in copy.get_all_exercises()] == ['A']
            assert len(copy.get_all_workouts()) == 1
        finally:
            copy.close()

    def test_old_database_without_timestamps_is_upgraded(self, tmp_path):
        path = tmp_path / 'old.db'
        first = Database(str(path))
        first.add_exercise('A')
        log_sets(first, date(2025, 3, 27), 'A', [(45, 10, 3)])
        first._cursor.execute('ALTER TABLE Workouts DROP COLUMN created_at;')
        first.commit()
        first.close()

        upgraded = Database(str(path))
        try:
            row = upgraded.get_all_workouts()[0]
            assert row.weight == 45.0
            assert row.created_at is None
            upgraded.add_set('A', weight=46, repetitions=10, session_id=upgraded.open_session(date.today()).id)
            assert upgraded.get_all_workouts()[-1].created_at is not None
        finally:
            upgraded.close()
