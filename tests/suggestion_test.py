from database.suggestion import adapt_in_session, suggest_next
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
            {'weight': 45, 'repetitions': 8, 'feeling': 1, 'units': 'kg'},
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

    def test_a_normal_weight_never_drops_to_zero(self):
        previous = [{'weight': 2.5, 'repetitions': 10, 'feeling': 1, 'units': 'kg'}]
        assert suggest_next(previous, NORMAL, 2.5)['weight'] == 2.5
        previous = [{'weight': 4.0, 'repetitions': 10, 'feeling': 1, 'units': 'kg'}]
        assert suggest_next(previous, NORMAL, 2.5)['weight'] == 1.5

    def test_assisted_weight_can_reach_zero(self):
        previous = [{'weight': 2.5, 'repetitions': 8, 'feeling': 5, 'units': 'kg'}]
        assert suggest_next(previous, ASSISTED, 2.5)['weight'] == 0.0

    def test_one_tired_last_set_does_not_lower_the_weight(self):
        previous = [
            {'weight': 22.5, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
            {'weight': 22.5, 'repetitions': 10, 'feeling': 4, 'units': 'kg'},
            {'weight': 22.5, 'repetitions': 10, 'feeling': 2, 'units': 'kg'},
        ]
        result = suggest_next(previous, NORMAL, 2.5)
        assert result['weight'] == 22.5
        assert '5·4·2' in result['reason'] and 'оставляем' in result['reason']

    def test_hard_for_most_sets_lowers_the_weight(self):
        previous = [{'weight': 40, 'repetitions': 10, 'feeling': 1, 'units': 'kg'}] * 2 + [
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'units': 'kg'}]
        assert suggest_next(previous, NORMAL, 2.5)['weight'] == 37.5

    def test_missed_reps_count_as_the_limit(self):
        previous = [
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
            {'weight': 40, 'repetitions': 7, 'feeling': 3, 'units': 'kg'},
            {'weight': 40, 'repetitions': 7, 'feeling': 3, 'units': 'kg'},
        ]
        assert suggest_next(previous, NORMAL, 2.5)['weight'] == 37.5

    def test_the_working_weight_is_the_heaviest_one(self):
        previous = [
            {'weight': 7.5, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
            {'weight': 10, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
            {'weight': 10, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
        ]
        assert suggest_next(previous, NORMAL, 2.5)['weight'] == 10

    def test_assisted_uses_the_lightest_help(self):
        previous = [
            {'weight': 14, 'repetitions': 8, 'feeling': 3, 'units': 'kg'},
            {'weight': 10, 'repetitions': 8, 'feeling': 5, 'units': 'kg'},
            {'weight': 10, 'repetitions': 8, 'feeling': 4, 'units': 'kg'},
        ]
        assert suggest_next(previous, ASSISTED, 2.5)['weight'] == 7.5

    def test_adapting_inside_the_workout(self):
        easy = {'weight': 40, 'repetitions': 10, 'feeling': 5}
        moved, reason = adapt_in_session(easy, NORMAL, 2.5)
        assert moved['weight'] == 42.5 and 'лёгким' in reason
        assert adapt_in_session({'weight': 40, 'repetitions': 10, 'feeling': 3}, NORMAL, 2.5) is None
        moved, _ = adapt_in_session({'weight': 20, 'repetitions': 8, 'feeling': 5}, ASSISTED, 2.5)
        assert moved['weight'] == 17.5
        moved, _ = adapt_in_session({'weight': 40, 'repetitions': 10, 'feeling': 1}, NORMAL, 2.5)
        assert moved['weight'] == 37.5
