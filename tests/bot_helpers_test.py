import sqlite3

from bot_choices import (
    feeling_button_label,
    feeling_legend_html,
    format_feeling,
    humanize_error,
    parse_number,
    reference_metrics,
    rep_options,
    speed_options,
    time_options,
    validate_cardio,
    validate_strength,
    weight_options,
)
from machine_settings import dump_settings, format_settings, parse_settings


class TestBotHelpers:
    def test_validate_strength(self):
        assert validate_strength(40, 10) is None
        assert validate_strength(-1, 10) == 'Вес не может быть отрицательным.'
        assert validate_strength(40, -8) == 'Повторения должны быть больше нуля.'

    def test_validate_strength_bounds(self):
        assert validate_strength(1000, 10) is not None
        assert validate_strength(40, 1000) is not None
        assert validate_strength(40, 8.5) == 'Повторения — целое число.'

    def test_parse_number_rejects_garbage_nan_and_inf(self):
        assert parse_number('42,5') == 42.5
        assert parse_number(' 40 ') == 40
        for bad in ('abc', 'nan', 'inf', '-inf', ''):
            assert parse_number(bad) is None

    def test_validate_cardio(self):
        assert validate_cardio(60, 8.5) is None
        assert validate_cardio(0, 8.5) == 'Время должно быть больше нуля.'
        assert validate_cardio(60, 0) == 'Скорость должна быть больше нуля.'

    def test_humanize_integrity_errors(self):
        assert 'псевдоним' in humanize_error(
            sqlite3.IntegrityError('UNIQUE constraint failed: Exercises.alias')
        ).lower()
        assert 'именем' in humanize_error(
            sqlite3.IntegrityError('UNIQUE constraint failed: Exercises.name')
        ).lower()
        assert 'сегодняшней' in humanize_error(
            sqlite3.IntegrityError(
                'UNIQUE constraint failed: Schedule.session_id, Schedule.exercise_id'
            )
        ).lower()
        assert 'CHECK' not in humanize_error(sqlite3.IntegrityError('CHECK constraint failed'))

    def test_weight_options_around_last(self):
        assert weight_options(40) == [35.0, 37.5, 40.0, 42.5, 45.0]
        assert weight_options(1)[0] == 0.0
        assert weight_options(None) == []

    def test_rep_options_default_to_ten(self):
        assert rep_options(None) == [6, 8, 10, 12, 14]
        assert 10 in rep_options(10)
        assert rep_options(8) == [4, 6, 8, 10, 12]

    def test_cardio_options(self):
        assert 180 in time_options(None)
        assert 8.0 in speed_options(None)

    def test_reference_keeps_repetitions_when_weight_changes(self):
        draft = reference_metrics(
            {'weight': 40, 'repetitions': 8, 'units': 'kg'},
            None,
            None,
            weight_override=37.5,
        )
        assert draft['weight'] == 37.5
        assert draft['repetitions'] == 8

    def test_reference_fills_reps_when_only_weight_is_known(self):
        draft = reference_metrics(None, None, None, weight_override=37.5)
        assert draft['weight'] == 37.5
        assert draft['repetitions'] == 10

    def test_settings_roundtrip(self):
        raw = dump_settings([
            {'name': 'седло', 'value': 3},
            {'name': 'ручка', 'value': 8},
        ])
        items, legacy = parse_settings(raw)
        assert legacy is None
        assert items == [{'name': 'седло', 'value': 3}, {'name': 'ручка', 'value': 8}]
        assert 'седло — 3' in format_settings(raw)

    def test_settings_line_format(self):
        items, legacy = parse_settings('седло - 3\nручка: 8')
        assert legacy is None
        assert items[0]['value'] == 3
        assert items[1]['value'] == 8

    def test_feeling_labels(self):
        assert feeling_button_label(5) == '😎 5'
        assert format_feeling(3) == '😤3'
        legend = feeling_legend_html()
        assert 'халтурные' in legend
        assert 'могу ещё' in legend
