"""Pure helpers for bot prompts, quick choices and error texts."""

import math
import sqlite3

REP_OFFSETS = (-2, -1, 0, 1, 2)
TIME_OFFSETS = (-60, -30, 0, 30, 60)
SPEED_OFFSETS = (-1, -0.5, 0, 0.5, 1)
DEFAULT_REPS = 10
STEP_CHOICES = (1.25, 2.5, 5, 10)

# Sanity bounds so a typo ("1000" instead of "100") does not reach the history.
MAX_WEIGHT = 500
MAX_REPS = 200
MAX_TIME = 4 * 3600
MAX_SPEED = 40

# How hard the set was: the reserve of reps at the end (missed reps are read from the reps).
FEELING_ICONS = {
    1: '😩',
    2: '😓',
    3: '😤',
    4: '🙂',
    5: '😎',
}
FEELING_HINTS = {
    1: 'на пределе: последний повтор еле вытянул',
    2: 'тяжело: запас около одного повтора',
    3: 'рабочий: запас 2–3 повтора',
    4: 'комфортно: запас 3–4 повтора',
    5: 'легко: мог взять заметно тяжелее',
}
# Cardio: how much reserve was left at the end of the stage.
CARDIO_FEELING_HINTS = {
    1: 'не дотянул или пришлось сбавить',
    2: 'на пределе',
    3: 'тяжело, хватило бы ещё минуты',
    4: 'уверенно, мог ещё 3–5 минут или быстрее',
    5: 'легко, мог долго или быстрее',
}

UNIT_LABELS = {'kg': 'кг', 'lbs': 'фунт', 'kph': 'км/ч', 'mph': 'миль/ч'}


def feeling_button_label(value: int) -> str:
    return f'{FEELING_ICONS[value]} {value}'


def format_feeling(value: int | None) -> str:
    if value is None:
        return ''
    icon = FEELING_ICONS.get(int(value), '')
    return f'{icon}{value}'.strip() if icon else str(value)


def feeling_legend_html(cardio: bool = False) -> str:
    hints = CARDIO_FEELING_HINTS if cardio else FEELING_HINTS
    lines = [f'{number} {FEELING_ICONS[number]} — {hints[number]}' for number in range(1, 6)]
    return '\n'.join(lines)


def unit_label(units: str | None) -> str:
    return UNIT_LABELS.get(units or '', units or '')


def fmt_num(value) -> str:
    number = float(value)
    if number == int(number):
        return str(int(number))
    return f'{number:g}'


def _around(center, offsets, *, minimum, include_center: bool, digits: int = 2) -> list:
    values: list = []
    for offset in offsets:
        if offset == 0 and not include_center:
            continue
        value = round(center + offset, digits)
        if value < minimum:
            continue
        if value not in values:
            values.append(value)
    return values


def weight_options(base: float | None, step: float | None = None, *, include_center: bool = False) -> list[float]:
    """Weights one and two steps below/above ``base`` (the plan itself has its own button)."""
    if base is None:
        return []
    step = step or 2.5
    return _around(
        float(base), (-2 * step, -step, 0, step, 2 * step), minimum=0.01, include_center=include_center
    )


def rep_options(base: int | None, *, include_center: bool = False) -> list[int]:
    center = DEFAULT_REPS if base is None else int(base)
    return _around(center, REP_OFFSETS, minimum=1, include_center=include_center, digits=0)


def time_options(base: int | None, *, include_center: bool = False) -> list[int]:
    """Cardio stage times around the plan: ±30 s and ±1 min."""
    center = 180 if base is None else int(base)
    return _around(center, TIME_OFFSETS, minimum=30, include_center=include_center, digits=0)


def speed_options(base: float | None, *, include_center: bool = False) -> list[float]:
    center = 8.0 if base is None else float(base)
    return _around(center, SPEED_OFFSETS, minimum=0.5, include_center=include_center)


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
    *,
    plan_wins: bool = False,
) -> dict:
    """
    Build the next-set draft.

    The current session wins over the previous one. A weight override replaces
    only the weight, so repetitions stay filled. ``plan_wins`` lets the suggestion
    beat the current session (cardio: stage n of the previous workout).
    """
    base: dict = {}
    sources = (previous_last, current_last, suggestion) if plan_wins else (
        previous_last, suggestion, current_last
    )
    for source in sources:
        if not source:
            continue
        for key in ('weight', 'repetitions', 'time', 'speed', 'units', 'feeling',
                    'level', 'rpm_min', 'rpm_max'):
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
    if seconds <= 0:
        return 'Время должно быть больше нуля.'
    if seconds > MAX_TIME:
        return 'Время не больше 4 часов.'
    return None


def parse_rpm(text: str) -> tuple[int, int] | None:
    """``62`` or ``60-65`` / ``60–65``. Returns (min, max) or None."""
    cleaned = str(text).strip().replace('–', '-').replace('—', '-').replace(' ', '')
    if not cleaned:
        return None
    parts = cleaned.split('-')
    if len(parts) not in (1, 2) or not all(part.isdigit() for part in parts):
        return None
    low = int(parts[0])
    high = int(parts[-1])
    if low <= 0 or high <= 0 or high < low or high > 200:
        return None
    return low, high


def validate_level(level: float) -> str | None:
    if level <= 0:
        return 'Сопротивление должно быть больше нуля.'
    if level > 40:
        return 'Сопротивление не больше 40.'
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
