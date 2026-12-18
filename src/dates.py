"""Workout dates: typed input, the quick-pick list and display labels."""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEKDAYS = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
MIN_YEAR = 2020
QUICK_DAYS = 7

_DOTTED = re.compile(r'^(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?$')
_ISO = re.compile(r'^(\d{4})-(\d{1,2})-(\d{1,2})$')


def parse_date(text: str, today: date) -> date | None:
    """
    ``15.12``, ``15.12.26``, ``15.12.2026`` or ``2026-12-15``.

    Without a year, the latest such day that is not in the future is meant.
    Returns ``None`` for anything that is not a real calendar date.
    """
    value = text.strip().lower()
    iso = _ISO.match(value)
    try:
        if iso:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        dotted = _DOTTED.match(value)
        if not dotted:
            return None
        day, month, year = int(dotted.group(1)), int(dotted.group(2)), dotted.group(3)
        if year is None:
            candidate = date(today.year, month, day)
            if candidate > today:
                candidate = date(today.year - 1, month, day)
            return candidate
        full_year = int(year) + 2000 if len(year) == 2 else int(year)
        return date(full_year, month, day)
    except ValueError:
        return None


def validate_workout_date(value: date, today: date) -> str | None:
    if value > today:
        return 'Эта дата ещё не наступила.'
    if value.year < MIN_YEAR:
        return f'Слишком давно: раньше {MIN_YEAR} года.'
    return None


def short_label(value: date) -> str:
    """``чт 17.12``"""
    return f'{WEEKDAYS[value.weekday()]} {value.day:02d}.{value.month:02d}'


def relative_label(value: date, today: date) -> str:
    delta = (today - value).days
    if delta == 0:
        return 'сегодня'
    if delta == 1:
        return 'вчера'
    if delta == 2:
        return 'позавчера'
    return f'{delta} {days_word(delta)} назад'


def days_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return 'день'
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return 'дня'
    return 'дней'


def quick_days(today: date, *, include_today: bool = False) -> list[date]:
    """The last week, newest first."""
    start = 0 if include_today else 1
    return [today - timedelta(days=offset) for offset in range(start, QUICK_DAYS + 1)]
