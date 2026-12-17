import pytest
import sqlite3

from src.database.tables.workouts import SetRecord, WorkoutsTable


class TestSetRecord:
    weight_example = {
        'schedule_id': 9999,
        'position': 0,
        'weight': 45,
        'repetitions': 10,
        'units': 'kg',
        'feeling': 3,
    }
    speed_example = {
        'schedule_id': 9999,
        'position': 0,
        'time': 600,
        'speed': 8.5,
        'units': 'kph',
        'feeling': 3,
    }

    def test_feeling(self):
        for example in [dict(self.weight_example), dict(self.speed_example)]:
            for i in range(-10, 10):
                example['feeling'] = i
                if 1 <= i <= 5:
                    assert SetRecord(**example)
                else:
                    with pytest.raises(ValueError):
                        SetRecord(**example)
            example['feeling'] = None
            assert SetRecord(**example)

    def test_units(self):
        example = dict(self.weight_example)
        for val in ['kg', 'lbs', None]:
            example['units'] = val
            assert SetRecord(**example)
        for val in ['kph', 'mph', '', 'ggg']:
            example['units'] = val
            with pytest.raises(ValueError):
                SetRecord(**example)

        example = dict(self.speed_example)
        for val in ['kph', 'mph', None]:
            example['units'] = val
            assert SetRecord(**example)
        for val in ['kg', 'lbs', '', 'ggg']:
            example['units'] = val
            with pytest.raises(ValueError):
                SetRecord(**example)

    def test_requires_metrics(self):
        with pytest.raises(ValueError):
            SetRecord(schedule_id=1, position=0)


@pytest.fixture
def workouts_table():
    connection = sqlite3.connect(':memory:')
    cursor = connection.cursor()
    cursor.execute('PRAGMA foreign_keys = OFF;')
    table = WorkoutsTable(cursor)
    table.create()
    yield table
    connection.close()


class TestWorkouts:
    def test_add_and_count_sets(self, workouts_table):
        workouts_table.add_set(
            SetRecord(schedule_id=1, position=0, weight=40, repetitions=10, feeling=4)
        )
        workouts_table.add_set(
            SetRecord(schedule_id=1, position=1, weight=42.5, repetitions=8, feeling=3)
        )
        assert workouts_table.count_sets(1) == 2
        last = workouts_table.get_last_set(1)
        assert last[4] == 42.5
        assert last[3] == 1

    def test_unique_position(self, workouts_table):
        workouts_table.add_set(
            SetRecord(schedule_id=1, position=0, weight=40, repetitions=10)
        )
        with pytest.raises(sqlite3.IntegrityError):
            workouts_table.add_set(
                SetRecord(schedule_id=1, position=0, weight=45, repetitions=8)
            )

    def test_delete_last_and_by_schedule(self, workouts_table):
        workouts_table.add_set(
            SetRecord(schedule_id=1, position=0, weight=40, repetitions=10)
        )
        workouts_table.add_set(
            SetRecord(schedule_id=2, position=0, time=60, speed=8.0, units='kph')
        )
        last = workouts_table.get_last_set(1)
        workouts_table.delete_set(last[0])
        assert workouts_table.count_sets(1) == 0
        workouts_table.delete_workouts_by_schedule(2)
        assert workouts_table.count_sets(2) == 0
