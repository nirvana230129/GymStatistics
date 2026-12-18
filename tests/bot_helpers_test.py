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

    def test_weight_options_are_steps_around_the_plan_without_the_plan(self):
        assert weight_options(40) == [35.0, 37.5, 42.5, 45.0]
        assert weight_options(40, 5) == [30.0, 35.0, 45.0, 50.0]
        assert weight_options(2.5, 1.25) == [1.25, 3.75, 5.0]
        assert weight_options(40, include_center=True)[2] == 40.0
        assert weight_options(None) == []
        assert all(value > 0 for value in weight_options(1))

    def test_rep_options(self):
        assert rep_options(10) == [8, 9, 11, 12]
        assert rep_options(None, include_center=True) == [8, 9, 10, 11, 12]
        assert rep_options(1) == [2, 3]

    def test_cardio_options_are_30_seconds_and_a_minute_around(self):
        assert time_options(180) == [120, 150, 210, 240]
        assert time_options(60) == [30, 90, 120]
        assert speed_options(7.0) == [6.0, 6.5, 7.5, 8.0]
        assert 8.0 in speed_options(None, include_center=True)

    def test_plan_can_beat_the_current_session(self):
        current = {'time': 180, 'speed': 6.0}
        plan = {'time': 240, 'speed': 9.0}
        assert reference_metrics(current, plan, None)['speed'] == 6.0
        assert reference_metrics(current, plan, None, plan_wins=True)['speed'] == 9.0

    def test_cardio_feeling_scale_is_about_reserve(self):
        legend = feeling_legend_html(cardio=True)
        assert 'на пределе' in legend and 'минуты' in legend
        assert 'халтурные' not in legend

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
        assert 'на пределе' in legend
        assert 'запас' in legend
