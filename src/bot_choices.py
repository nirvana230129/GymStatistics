"""Pure helpers for bot prompts, quick choices and error texts."""

import math
import sqlite3

WEIGHT_OFFSETS = (-5, -2.5, 0, 2.5, 5)
REP_OFFSETS = (-4, -2, 0, 2, 4)
DEFAULT_REPS = 10

# Sanity bounds so a typo ("1000" instead of "100") does not reach the history.
MAX_WEIGHT = 500
MAX_REPS = 200
MAX_TIME = 4 * 3600
MAX_SPEED = 40

# How the set went relative to the planned reps / quality.
FEELING_ICONS = {
    1: '😩',
    2: '😓',
    3: '😤',
    4: '🙂',
    5: '😎',
}
FEELING_HINTS = {
    1: 'сделал на несколько меньше, чем надо',
    2: 'все повторы, но последние были халтурные',
    3: 'все повторы, последние еле-еле',
    4: 'все повторы, в конце небольшое напряжение',
    5: 'все повторы, могу ещё',
}


def feeling_button_label(value: int) -> str:
    return f'{FEELING_ICONS[value]} {value}'


def format_feeling(value: int | None) -> str:
    if value is None:
        return ''
    icon = FEELING_ICONS.get(int(value), '')
    return f'{icon}{value}'.strip() if icon else str(value)


def feeling_legend_html() -> str:
    lines = [f'{number} {FEELING_ICONS[number]} — {FEELING_HINTS[number]}' for number in range(1, 6)]
    return '\n'.join(lines)


def fmt_num(value) -> str:
    number = float(value)
    if number == int(number):
        return str(int(number))
    return f'{number:g}'


def weight_options(base: float | None) -> list[float]:
    if base is None:
        return []
    values: list[float] = []
    for offset in WEIGHT_OFFSETS:
        value = round(float(base) + offset, 2)
        if value < 0:
            value = 0.0
        if value not in values:
            values.append(value)
    return values


def rep_options(base: int | None) -> list[int]:
    center = DEFAULT_REPS if base is None else int(base)
    values: list[int] = []
    for offset in REP_OFFSETS:
        value = center + offset
        if value >= 1 and value not in values:
            values.append(value)
    return values


def time_options(base: int | None) -> list[int]:
    center = 180 if base is None else int(base)
    values: list[int] = []
    for offset in (-120, -60, 0, 60, 120):
        value = center + offset
        if value >= 30 and value not in values:
            values.append(value)
    return values


def speed_options(base: float | None) -> list[float]:
    center = 8.0 if base is None else float(base)
    values: list[float] = []
    for offset in (-1, -0.5, 0, 0.5, 1):
        value = round(center + offset, 2)
        if value >= 0.5 and value not in values:
            values.append(value)
    return values


def setting_value_options(current=None) -> list[int]:
    if current is None:
        return list(range(1, 9))
    center = int(float(current))
    values = []
    for value in range(center - 2, center + 3):
        if value >= 0 and value not in values:
            values.append(value)
    return values


def reference_metrics(
    current_last: dict | None,
    suggestion: dict | None,
    previous_last: dict | None,
    weight_override: float | None = None,
) -> dict:
    """
    Build the next-set draft.

    The current session wins over the previous one. A weight override replaces
    only the weight, so repetitions stay filled.
    """
    base: dict = {}
    for source in (previous_last, suggestion, current_last):
        if not source:
            continue
        for key in ('weight', 'repetitions', 'time', 'speed', 'units', 'feeling'):
            if source.get(key) is not None:
                base[key] = source[key]
    if weight_override is not None:
        base['weight'] = weight_override
    if base.get('weight') is not None and base.get('repetitions') is None:
        base['repetitions'] = DEFAULT_REPS
    return base


def parse_number(text: str) -> float | None:
    """Parse "42,5" / "42.5"; reject garbage, NaN and infinity."""
    try:
        value = float(str(text).strip().replace(',', '.'))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def validate_weight(weight: float) -> str | None:
    if weight < 0:
        return 'Вес не может быть отрицательным.'
    if weight > MAX_WEIGHT:
        return f'Вес не больше {MAX_WEIGHT} кг.'
    return None


def validate_reps(repetitions: float) -> str | None:
    if repetitions != int(repetitions):
        return 'Повторения — целое число.'
    if repetitions <= 0:
        return 'Повторения должны быть больше нуля.'
    if repetitions > MAX_REPS:
        return f'Повторений не больше {MAX_REPS}.'
    return None


def validate_time(seconds: float) -> str | None:
    if seconds != int(seconds):
        return 'Время — целое число секунд.'
    if seconds <= 0:
        return 'Время должно быть больше нуля.'
    if seconds > MAX_TIME:
        return 'Время не больше 4 часов.'
    return None


def validate_speed(speed: float) -> str | None:
    if speed <= 0:
        return 'Скорость должна быть больше нуля.'
    if speed > MAX_SPEED:
        return f'Скорость не больше {MAX_SPEED}.'
    return None


def validate_strength(weight: float, repetitions: int) -> str | None:
    return validate_weight(weight) or validate_reps(repetitions)


def validate_cardio(time_val: int, speed: float) -> str | None:
    return validate_time(time_val) or validate_speed(speed)


def humanize_error(exc: Exception) -> str:
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, sqlite3.IntegrityError):
        message = str(exc).lower()
        if 'unique' in message and 'alias' in message:
            return 'Такой псевдоним уже занят.'
        if 'unique' in message and ('name' in message or 'exercises.name' in message):
            return 'Упражнение с таким именем уже есть.'
        if 'unique' in message and ('session_id' in message or 'exercise_id' in message):
            return 'Это упражнение уже есть в сегодняшней тренировке.'
        if 'unique' in message:
            return 'Такая запись уже есть.'
        return 'Не удалось сохранить. Проверь введённые данные.'
    return 'Не удалось сохранить. Попробуй ещё раз.'
