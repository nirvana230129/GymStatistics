import pytest
import sqlite3

from src.database.tables.schedule import ScheduleTable
from src.database.tables.exercises import ExercisesTable
from src.database.tables.sessions import SessionsTable


@pytest.fixture
def tables():
    connection = sqlite3.connect(':memory:')
    cursor = connection.cursor()
    exercises = ExercisesTable(cursor)
    sessions = SessionsTable(cursor)
    schedule = ScheduleTable(cursor)
    exercises.create()
    sessions.create()
    schedule.create()
    yield exercises, sessions, schedule
    connection.close()


class TestScheduleTable:
    def test_add_schedule_record(self, tables):
        exercises, sessions, schedule = tables
        id1 = exercises.add_exercise('A')
        id2 = exercises.add_exercise('B')
        id3 = exercises.add_exercise('C')
        session_id = sessions.add_session('2024-01-01')

        schedule.add_schedule_record(session_id, id1, 0)
        schedule.add_schedule_record(session_id, id2, 1)

        with pytest.raises(sqlite3.IntegrityError):
            schedule.add_schedule_record(session_id, id3, 0)
        with pytest.raises(sqlite3.IntegrityError):
            schedule.add_schedule_record(session_id, id1, 2)

    def test_next_order_number(self, tables):
        exercises, sessions, schedule = tables
        id1 = exercises.add_exercise('A')
        session_id = sessions.add_session('2024-01-01')
        assert schedule.next_order_number(session_id) == 0
        schedule.add_schedule_record(session_id, id1, 0)
        assert schedule.next_order_number(session_id) == 1

    def test_delete_schedule_by_session(self, tables):
        exercises, sessions, schedule = tables
        id1 = exercises.add_exercise('A')
        id2 = exercises.add_exercise('B')
        s1 = sessions.add_session('2024-01-01')
        s2 = sessions.add_session('2024-01-02')
        schedule.add_schedule_record(s1, id1, 0)
        schedule.add_schedule_record(s1, id2, 1)
        schedule.add_schedule_record(s2, id1, 0)

        deleted = schedule.delete_schedule_by_session(s1)
        assert len(deleted) == 2
        assert schedule.get_all_data() == [(3, s2, id1, 0)]
