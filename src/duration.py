"""Cardio time: shown as ``м:сс``, typed as minutes by default (seconds need a suffix)."""

from __future__ import annotations

import math
import re

_COLON = re.compile(r'^(\d+):(\d{1,2})(?::(\d{1,2}))?$')
_NUMBER = re.compile(r'^(\d+(?:[.,]\d+)?)\s*([a-zа-яё]*)$')
_SECONDS = re.compile(r'^(с|сек\w*|s|sec\w*)$')
_MINUTES = re.compile(r'^(м|мин\w*|m|min\w*)$')


def format_clock(seconds: float) -> str:
    """180 -> ``3:00``, 90 -> ``1:30``, 3725 -> ``1:02:05``."""
    total = max(0, int(round(seconds)))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{secs:02d}'
    return f'{minutes}:{secs:02d}'


def parse_duration(text: str) -> int | None:
    """
    Seconds from user input, or ``None`` when it is not a duration.

    ``3`` and ``1,5`` are minutes (180 s, 90 s); ``1:30`` is 1 min 30 s;
    seconds need a suffix: ``45с``, ``45 сек``, ``45 секунд``, ``45s``.
    """
    value = str(text).strip().lower()
    if not value:
        return None

    colon = _COLON.match(value)
    if colon:
        first, second, third = colon.groups()
        if third is None:
            minutes, secs = int(first), int(second)
            if secs >= 60:
                return None
            return minutes * 60 + secs
        hours, minutes, secs = int(first), int(second), int(third)
        if minutes >= 60 or secs >= 60:
            return None
        return hours * 3600 + minutes * 60 + secs

    number = _NUMBER.match(value)
    if not number:
        return None
    amount = float(number.group(1).replace(',', '.'))
    suffix = number.group(2)
    if not math.isfinite(amount):
        return None
    if suffix == '' or _MINUTES.match(suffix):
        return int(round(amount * 60))
    if _SECONDS.match(suffix):
        return int(round(amount))
    return None
