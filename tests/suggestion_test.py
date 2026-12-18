from database.suggestion import suggest_next
from database.tables.exercises import ASSISTED, NORMAL


class TestSuggestion:
    def test_no_history(self):
        assert suggest_next([], NORMAL, 2.5) is None

    def test_easy_increases_normal_weight(self):
        previous = [
            {'weight': 40, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
            {'weight': 40, 'repetitions': 10, 'feeling': 4, 'units': 'kg'},
        ]
        result = suggest_next(previous, NORMAL, 2.5)
        assert result['weight'] == 42.5
        assert result['repetitions'] == 10

    def test_hard_decreases_normal_weight(self):
        previous = [
            {'weight': 45, 'repetitions': 8, 'feeling': 2, 'units': 'kg'},
        ]
        result = suggest_next(previous, NORMAL, 2.5)
        assert result['weight'] == 42.5

    def test_easy_decreases_assisted_weight(self):
        previous = [
            {'weight': 20, 'repetitions': 8, 'feeling': 5, 'units': 'kg'},
        ]
        result = suggest_next(previous, ASSISTED, 2.5)
        assert result['weight'] == 17.5

    def test_neutral_keeps_weight(self):
        previous = [
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
        ]
        result = suggest_next(previous, NORMAL, 2.5)
        assert result['weight'] == 40

    def test_cardio_copies_last_interval(self):
        previous = [
            {'time': 180, 'speed': 5.5, 'feeling': 4, 'units': 'kph'},
            {'time': 60, 'speed': 8.5, 'feeling': 3, 'units': 'kph'},
        ]
        result = suggest_next(previous, None, None)
        assert result['time'] == 60
        assert result['speed'] == 8.5
        assert result['weight'] is None
