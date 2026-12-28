import pytest
import sqlite3

from database.tables.exercises import (
    ExercisesTable,
    STRENGTH,
    CARDIO,
    NORMAL,
    DEFAULT_WEIGHT_STEP,
)


@pytest.fixture
def exercises_table():
    connection = sqlite3.connect(':memory:')
    cursor = connection.cursor()
    table = ExercisesTable(cursor)
    table.create()
    yield table
    connection.close()


class TestExercises:
    exercise1 = {
        'exercise_name': 'A',
        'alias': 'a',
        'target_muscle_group': 'z',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
        'machine_settings': 'seat: 4',
    }
    exercise2 = {
        'exercise_name': 'B',
        'alias': 'b',
        'target_muscle_group': None,
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    }
    cardio_exercise = {
        'exercise_name': 'Treadmill',
        'exercise_type': CARDIO,
    }

    def test_create(self, exercises_table):
        assert exercises_table

    def test_add_exercise(self, exercises_table):
        exercises_table.add_exercise(**self.exercise1)
        exercises_table.add_exercise(**self.exercise2)
        exercises_table.add_exercise(**self.cardio_exercise)

        with pytest.raises(sqlite3.IntegrityError):
            exercises_table.add_exercise(
                exercise_name='A',
                alias='c',
                target_muscle_group='z',
            )
        with pytest.raises(sqlite3.IntegrityError):
            exercises_table.add_exercise(
                exercise_name='C',
                alias='a',
            )

    def test_empty_alias_stored_as_null(self, exercises_table):
        exercises_table.add_exercise(exercise_name='A', alias='')
        exercises_table.add_exercise(exercise_name='B', alias='')
        rows = exercises_table.get_all_data()
        assert rows[0][2] is None
        assert rows[1][2] is None

    def test_get_exercise_id(self, exercises_table):
        exercises_table.add_exercise(**self.exercise1)
        exercises_table.add_exercise(**self.exercise2)

        assert exercises_table.get_exercise_id('A') == 1
        assert exercises_table.get_exercise_id('B') == 2
        assert exercises_table.get_exercise_id('a', may_be_alias=True) == 1
        assert exercises_table.get_exercise_id('C') is None

    def test_get_exercise(self, exercises_table):
        exercises_table.add_exercise(**self.exercise1)
        assert exercises_table.get_exercise('A') == (
            1, 'A', 'a', 'z', STRENGTH, NORMAL, 'seat: 4', DEFAULT_WEIGHT_STEP, 0, None, None
        )

    def test_update_settings_and_step(self, exercises_table):
        exercises_table.add_exercise(**self.exercise1)
        exercises_table.update_machine_settings(1, 'seat: 5')
        exercises_table.update_weight_step(1, 5.0)
        row = exercises_table.get_exercise('A')
        assert row[6] == 'seat: 5'
        assert row[7] == 5.0

    def test_delete_exercise(self, exercises_table):
        exercises_table.add_exercise(**self.exercise1)
        exercises_table.add_exercise(**self.exercise2)
        exercises_table.delete_by_id(1)
        assert exercises_table.get_all_data() == [
            (2, 'B', 'b', None, STRENGTH, NORMAL, None, DEFAULT_WEIGHT_STEP, 0, None, None)
        ]
