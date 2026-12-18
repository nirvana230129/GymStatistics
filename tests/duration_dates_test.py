from datetime import date

import pytest

from catalog import MUSCLE_GROUPS, canonical_group, group_options, group_sort_key
from dates import (
    days_word,
    parse_date,
    quick_days,
    relative_label,
    short_label,
    validate_workout_date,
)
from duration import format_clock, parse_duration

TODAY = date(2026, 12, 18)


class TestDuration:
    @pytest.mark.parametrize('text, seconds', [
        ('3', 180), ('1', 60), ('1,5', 90), ('1.5', 90), ('0.5', 30),
        ('1:30', 90), ('0:45', 45), ('12:05', 725), ('1:02:03', 3723),
        ('45с', 45), ('45 с', 45), ('45 сек', 45), ('45 секунд', 45), ('1 секунда', 1), ('45s', 45),
        ('90 sec', 90), ('2м', 120), ('2 мин', 120), ('2 минуты', 120), ('2 min', 120),
        ('  3  ', 180),
    ])
    def test_parse(self, text, seconds):
        assert parse_duration(text) == seconds

    @pytest.mark.parametrize('text', ['', 'abc', '1:75', '1:30:99', '3 кг', '-3', 'nan', '1:2:3:4', '3 часа'])
    def test_parse_rejects(self, text):
        assert parse_duration(text) is None

    def test_format(self):
        assert format_clock(180) == '3:00'
        assert format_clock(90) == '1:30'
        assert format_clock(5) == '0:05'
        assert format_clock(3725) == '1:02:05'
        assert format_clock(-4) == '0:00'

    def test_roundtrip(self):
        for seconds in (30, 59, 60, 61, 725, 3600):
            assert parse_duration(format_clock(seconds)) == seconds


class TestDates:
    @pytest.mark.parametrize('text, expected', [
        ('15.12', date(2026, 12, 15)),
        ('15.12.26', date(2026, 12, 15)),
        ('15.12.2026', date(2026, 12, 15)),
        ('5/3', date(2026, 3, 5)),
        ('2026-12-15', date(2026, 12, 15)),
        ('  18.12 ', date(2026, 12, 18)),
        ('25.12', date(2025, 12, 25)),  # no year and still ahead: last year
    ])
    def test_parse(self, text, expected):
        assert parse_date(text, TODAY) == expected

    @pytest.mark.parametrize('text', ['', 'вчера', '31.02', '32.01', '15', '15.13', '2026-13-01', '1.1.1.1'])
    def test_parse_rejects(self, text):
        assert parse_date(text, TODAY) is None

    def test_leap_day(self):
        assert parse_date('29.02.2024', TODAY) == date(2024, 2, 29)
        assert parse_date('29.02.2025', TODAY) is None

    def test_validation(self):
        assert validate_workout_date(TODAY, TODAY) is None
        assert validate_workout_date(date(2026, 12, 19), TODAY) == 'Эта дата ещё не наступила.'
        assert 'давно' in validate_workout_date(date(2010, 1, 1), TODAY)

    def test_labels(self):
        assert short_label(date(2026, 12, 17)) == 'чт 17.12'
        assert relative_label(TODAY, TODAY) == 'сегодня'
        assert relative_label(date(2026, 12, 17), TODAY) == 'вчера'
        assert relative_label(date(2026, 12, 16), TODAY) == 'позавчера'
        assert relative_label(date(2026, 12, 13), TODAY) == '5 дней назад'
        assert relative_label(date(2026, 12, 7), TODAY) == '11 дней назад'
        assert relative_label(date(2026, 11, 27), TODAY) == '21 день назад'

    def test_days_word(self):
        assert [days_word(n) for n in (1, 2, 5, 11, 12, 21, 22, 25)] == [
            'день', 'дня', 'дней', 'дней', 'дней', 'день', 'дня', 'дней',
        ]

    def test_quick_days(self):
        days = quick_days(TODAY)
        assert days[0] == date(2026, 12, 17) and len(days) == 7
        assert quick_days(TODAY, include_today=True)[0] == TODAY


class TestCatalog:
    def test_order_is_top_to_bottom(self):
        names = ['Кардио', 'Грудь', 'Шея', 'Квадрицепс', 'Плечи', 'Спина']
        assert sorted(names, key=group_sort_key) == ['Шея', 'Плечи', 'Грудь', 'Спина', 'Квадрицепс', 'Кардио']

    def test_custom_and_missing_groups_go_last(self):
        names = [None, 'Zeta', 'Грудь', 'Альфа']
        assert sorted(names, key=group_sort_key) == ['Грудь', 'Zeta', 'Альфа', None] or \
            sorted(names, key=group_sort_key)[0] == 'Грудь'
        assert sorted(names, key=group_sort_key)[-1] is None

    def test_legacy_names_are_recognised(self):
        assert canonical_group('Arms (Biceps)') == 'Бицепс'
        assert canonical_group('legs (hamstrings)') == 'Бицепс бедра'
        assert canonical_group('грудь') == 'Грудь'
        assert canonical_group('Моя группа') == 'Моя группа'
        assert canonical_group('  ') is None and canonical_group(None) is None

    def test_options_are_the_catalog_plus_custom(self):
        options = group_options(['Грудь', 'Моя группа', 'Back', 'Моя группа'])
        assert options[:len(MUSCLE_GROUPS)] == list(MUSCLE_GROUPS)
        assert options[len(MUSCLE_GROUPS):] == ['Моя группа']
