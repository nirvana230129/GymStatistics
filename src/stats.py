"""Pure statistics helpers: per-exercise progress and workout summaries."""

from __future__ import annotations

import html
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

from bot_choices import FEELING_ICONS, fmt_num, unit_label
from duration import format_clock
from plates import format_total

MODE_WEIGHT = 'weight'
MODE_ASSISTED = 'assisted'
MODE_BODYWEIGHT = 'bodyweight'
MODE_CARDIO = 'cardio'
MODE_BIKE = 'bike'


def exercise_mode(
    exercise_type: str | None, weight_type: str | None, cardio_kind: str | None = None
) -> str:
    """How an exercise is measured: weight x reps, assistance, reps only, treadmill or bike."""
    if exercise_type == 'cardio':
        return MODE_BIKE if cardio_kind == 'bike' else MODE_CARDIO
    if weight_type == 'assisted':
        return MODE_ASSISTED
    if weight_type == 'bodyweight':
        return MODE_BODYWEIGHT
    return MODE_WEIGHT


@dataclass(frozen=True)
class SetPoint:
    """One set (or cardio stage) reduced to what the charts need."""

    weight: float | None = None
    reps: int | None = None
    feeling: int | None = None
    time: int | None = None
    speed: float | None = None
    level: float | None = None


@dataclass(frozen=True)
class DayStat:
    """One exercise on one day.

    ``value`` is the headline metric: heaviest weight for strength (lightest
    assistance for assisted lifts), best reps for bodyweight and the time-weighted
    average speed for cardio. ``reps`` are the reps of the best set.
    """

    day: date
    sets: int
    value: float | None
    reps: int | None
    volume: float
    avg_feeling: float | None
    minutes: float | None = None
    distance: float | None = None
    peak_speed: float | None = None
    peak_seconds: int | None = None
    points: tuple[SetPoint, ...] = field(default=())
    body: float | None = None  # body weight on that day (assisted lifts)
    load: float | None = None  # what was really lifted: body weight minus the help


def _get(row, key: str):
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def _point(row) -> SetPoint:
    return SetPoint(
        weight=_get(row, 'weight'),
        reps=_get(row, 'repetitions'),
        feeling=_get(row, 'feeling'),
        time=_get(row, 'time'),
        speed=_get(row, 'speed'),
        level=_get(row, 'level'),
    )


def cardio_distance(rows) -> float:
    """Kilometres covered: sum of speed x time over the stages."""
    return sum((_get(row, 'speed') or 0) * (_get(row, 'time') or 0) for row in rows) / 3600


def body_lookup(entries: list[tuple[date, float]]):
    """``day -> body weight``: the latest measurement on or before it, else the first later one."""
    ordered = sorted(entries)
    days = [item[0] for item in ordered]

    def lookup(day: date) -> float | None:
        if not ordered:
            return None
        index = bisect_right(days, day)
        return ordered[index - 1][1] if index else ordered[0][1]

    return lookup


def summarize_days(
    days: list[tuple[str, list]], *, mode: str = MODE_WEIGHT, body_of=None, distance_of=None
) -> list[DayStat]:
    """Collapse ``[(iso_date, sets)]`` into one :class:`DayStat` per day.

    ``body_of`` (see :func:`body_lookup`) adds the body weight and the real load
    to assisted lifts.
    """
    result: list[DayStat] = []
    for iso_day, rows in days:
        if not rows:
            continue
        feelings = [_get(row, 'feeling') for row in rows if _get(row, 'feeling') is not None]
        avg_feeling = sum(feelings) / len(feelings) if feelings else None
        day = date.fromisoformat(iso_day)
        points = tuple(_point(row) for row in rows)

        if mode == MODE_BIKE:
            seconds = sum(_get(row, 'time') or 0 for row in rows)
            weighted = sum((_get(row, 'time') or 0) * (_get(row, 'level') or 0) for row in rows)
            levels = [_get(row, 'level') for row in rows if _get(row, 'level') is not None]
            peak = max(levels) if levels else None
            peak_seconds = sum(
                _get(row, 'time') or 0 for row in rows if peak is not None and _get(row, 'level') == peak
            )
            entered = distance_of(iso_day) if distance_of else None
            result.append(DayStat(
                day=day,
                sets=len(rows),
                value=round(weighted / seconds, 2) if seconds and levels else None,
                reps=None,
                volume=0.0,
                avg_feeling=avg_feeling,
                minutes=seconds / 60,
                distance=entered,
                peak_speed=peak,
                peak_seconds=peak_seconds,
                points=points,
            ))
            continue

        if mode == MODE_CARDIO:
            seconds = sum(_get(row, 'time') or 0 for row in rows)
            weighted = sum((_get(row, 'time') or 0) * (_get(row, 'speed') or 0) for row in rows)
            speeds = [_get(row, 'speed') for row in rows if _get(row, 'speed') is not None]
            peak = max(speeds) if speeds else None
            peak_seconds = sum(
                _get(row, 'time') or 0 for row in rows if peak is not None and _get(row, 'speed') == peak
            )
            result.append(DayStat(
                day=day,
                sets=len(rows),
                value=round(weighted / seconds, 2) if seconds else None,
                reps=None,
                volume=0.0,
                avg_feeling=avg_feeling,
                minutes=seconds / 60,
                distance=cardio_distance(rows),
                peak_speed=peak,
                peak_seconds=peak_seconds,
                points=points,
            ))
            continue

        rep_rows = [row for row in rows if _get(row, 'repetitions') is not None]
        if not rep_rows:
            continue

        if mode == MODE_BODYWEIGHT:
            best = max(_get(row, 'repetitions') for row in rep_rows)
            result.append(DayStat(
                day=day, sets=len(rows), value=float(best), reps=best, volume=0.0,
                avg_feeling=avg_feeling, points=points,
            ))
            continue

        weighted_rows = [row for row in rep_rows if _get(row, 'weight') is not None]
        if not weighted_rows:
            continue
        pick = min if mode == MODE_ASSISTED else max
        top_weight = pick(_get(row, 'weight') for row in weighted_rows)
        top_reps = max(
            _get(row, 'repetitions') for row in weighted_rows if _get(row, 'weight') == top_weight
        )
        volume = 0.0 if mode == MODE_ASSISTED else sum(
            _get(row, 'weight') * _get(row, 'repetitions') for row in weighted_rows
        )
        body = body_of(day) if body_of and mode == MODE_ASSISTED else None
        result.append(DayStat(
            day=day, sets=len(rows), value=float(top_weight), reps=top_reps, volume=volume,
            avg_feeling=avg_feeling, points=points, body=body,
            load=round(body - top_weight, 2) if body is not None else None,
        ))
    return result


def has_load_data(stats: list[DayStat]) -> bool:
    """True when the real load (body weight minus help) is known for at least two days."""
    return sum(1 for item in stats if item.load is not None) >= 2


def has_weight_data(stats: list[DayStat]) -> bool:
    """False when every set is bodyweight (weight 0 / empty): the weight block is pointless."""
    return any(item.value for item in stats if item.value is not None)


def personal_record(stats: list[DayStat], *, mode: str = MODE_WEIGHT) -> DayStat | None:
    scored = [item for item in stats if item.value is not None]
    if not scored:
        return None
    return (min if mode == MODE_ASSISTED else max)(scored, key=lambda item: item.value)


def plateau_streak(stats: list[DayStat]) -> int:
    """How many latest sessions in a row ended on the same headline value."""
    if not stats or stats[-1].value is None:
        return 0
    streak = 0
    for item in reversed(stats):
        if item.value != stats[-1].value:
            break
        streak += 1
    return streak


def format_duration(minutes: float) -> str:
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    if hours:
        return f'{hours} ч {mins:02d} мин'
    return f'{mins} мин'


def format_rest(seconds: float) -> str:
    return format_clock(seconds)


def format_avg_feeling(value: float) -> str:
    """Average feeling as icon + number: ``😤3``, ``🙂3.7``."""
    icon = FEELING_ICONS.get(min(5, max(1, int(round(value)))), '')
    number = f'{value:.1f}'
    if number.endswith('.0'):
        number = number[:-2]
    return f'{icon}{number}'


def _rpm_text(item: dict) -> str:
    low, high = item.get('rpm_min'), item.get('rpm_max')
    if low is None:
        return ''
    if high is None or high == low:
        return f'{low} об/мин'
    return f'{low}–{high} об/мин'


def _day_line(item: DayStat, *, mode: str) -> str:
    if mode == MODE_BIKE:
        value = f'сопр. {fmt_num(item.value)}' if item.value is not None else '—'
        text = f'{value} · {format_duration(item.minutes or 0)}'
        if item.distance:
            text += f' · {item.distance:.2f} км'
        if item.peak_speed is not None:
            text += f' · пик {fmt_num(item.peak_speed)}'
    elif mode == MODE_CARDIO:
        value = f'{fmt_num(item.value)} км/ч' if item.value is not None else '—'
        text = f'{value} · {format_duration(item.minutes or 0)} · {item.distance or 0:.1f} км'
        if item.peak_speed is not None:
            text += f' · пик {fmt_num(item.peak_speed)}'
    elif mode == MODE_BODYWEIGHT:
        text = f'{item.reps} повт. · {item.sets} подх.'
    elif mode == MODE_ASSISTED:
        text = f'помощь {fmt_num(item.value)} кг × {item.reps} · {item.sets} подх.'
        if item.load is not None:
            text += f' · нагрузка {fmt_num(item.load)} кг'
    else:
        text = f'{fmt_num(item.value)} кг × {item.reps} · {item.sets} подх.'
    if item.avg_feeling is not None:
        text += f' · ср. {item.avg_feeling:.1f}'
    return text


def format_progress(
    label: str,
    stats: list[DayStat],
    *,
    mode: str = MODE_WEIGHT,
    last: int = 5,
) -> str:
    """HTML caption: record, current level, plateau hint and the latest sessions."""
    lines = [f'<b>{html.escape(label)}</b> · тренировок: {len(stats)}']
    if not stats:
        lines.append('Данных пока нет.')
        return '\n'.join(lines)

    record = personal_record(stats, mode=mode)
    if record is not None:
        lines.append(
            f'Рекорд: {html.escape(_day_line(record, mode=mode))}'
            f' ({record.day.isoformat()})'
        )
    streak = plateau_streak(stats)
    if streak >= 3:
        lines.append(f'⏸ Уже {streak} тренировки подряд на одном уровне.')

    lines.append('')
    for item in stats[-last:][::-1]:
        lines.append(f'{item.day.isoformat()} — {html.escape(_day_line(item, mode=mode))}')
    return '\n'.join(lines)


def set_progress_note(prior: list[DayStat], mode: str, weight: float | None, reps: int | None) -> str | None:
    """``🏆 …`` for a record, else the change against the previous session (strength only)."""
    scored = [item for item in prior if item.value is not None]
    if not scored or reps is None or mode in (MODE_CARDIO, MODE_BIKE):
        return None
    last = scored[-1]

    if mode == MODE_BODYWEIGHT:
        if reps > max(item.reps or 0 for item in scored):
            return '🏆 Рекорд повторений!'
        change = reps - (last.reps or 0)
        if not change:
            return None
        return f"{'+' if change > 0 else '−'}{abs(change)} повт. к прошлому разу"

    if weight is None:
        return None
    better = (lambda a, b: a < b) if mode == MODE_ASSISTED else (lambda a, b: a > b)
    best = (min if mode == MODE_ASSISTED else max)(item.value for item in scored)
    if better(weight, best):
        return '🏆 Новый рекорд веса!' if mode != MODE_ASSISTED else '🏆 Меньше помощи, чем когда-либо!'
    if weight == best and reps > max(
        (item.reps or 0) for item in scored if item.value == best
    ):
        return '🏆 Рекорд повторений на этом весе!'
    change = weight - last.value
    if not change:
        return None
    sign = '+' if change > 0 else '−'
    return f'{sign}{fmt_num(abs(change))} кг к прошлому разу'


# --- one exercise inside a workout (history day screen) ---

def _reps_text(reps: list[int]) -> str:
    if len(set(reps)) == 1:
        return str(reps[0])
    shown = '/'.join(str(item) for item in reps[:6])
    return shown + ('…' if len(reps) > 6 else '')


def format_exercise_summary(entry: dict) -> str:
    """Short line for a day screen: ``2.5×10 ×3 · 😤3`` / ``3.2 км · 15 мин``."""
    sets = entry.get('sets') or []
    if not sets:
        mode = exercise_mode(entry.get('type'), entry.get('weight_type'), entry.get('cardio_kind'))
        return 'нет этапов' if mode in (MODE_CARDIO, MODE_BIKE) else 'нет подходов'
    mode = exercise_mode(entry.get('type'), entry.get('weight_type'), entry.get('cardio_kind'))
    feelings = [item['feeling'] for item in sets if item.get('feeling') is not None]

    if mode == MODE_BIKE:
        seconds = sum(item.get('time') or 0 for item in sets)
        levels = [item['level'] for item in sets if item.get('level') is not None]
        text = format_duration(seconds / 60)
        if levels:
            text += f' · сопр. {fmt_num(min(levels))}–{fmt_num(max(levels))}' if min(levels) != max(levels) else f' · сопр. {fmt_num(levels[0])}'
        if entry.get('distance'):
            text += f" · {entry['distance']:.2f} км"
    elif mode == MODE_CARDIO:
        seconds = sum(item.get('time') or 0 for item in sets)
        text = f'{cardio_distance(sets):.1f} км · {format_duration(seconds / 60)}'
    else:
        reps = [item['repetitions'] for item in sets if item.get('repetitions') is not None]
        same_reps = len(set(reps)) == 1
        times = f' ×{len(reps)}' if same_reps and len(reps) > 1 else ''
        if mode == MODE_BODYWEIGHT:
            text = f'{_reps_text(reps)} повт.{times}'
        else:
            weights = [item['weight'] for item in sets if item.get('weight') is not None]
            low, high = min(weights), max(weights)
            weight_text = fmt_num(low) if low == high else f'{fmt_num(low)}–{fmt_num(high)}'
            prefix = 'помощь ' if mode == MODE_ASSISTED else ''
            text = f'{prefix}{weight_text}×{_reps_text(reps)}{times}'

    if feelings:
        text += f' · {format_avg_feeling(sum(feelings) / len(feelings))}'
    return text


def format_set_line(item: dict, *, mode: str = MODE_WEIGHT, bar: float | None = None) -> str:
    """One set for lists: ``42.5 кг × 10, 😤3`` / ``8 повт.`` / ``3:00 @ 6 км/ч``."""
    units = unit_label(item.get('units'))
    if item.get('level') is not None and item.get('time') is not None:
        text = f"{format_clock(item.get('time') or 0)} · сопр. {fmt_num(item['level'])}"
        rpm = _rpm_text(item)
        if rpm:
            text += f' · {rpm}'
    elif mode in (MODE_CARDIO, MODE_BIKE) or (item.get('weight') is None and item.get('time') is not None):
        speed = fmt_num(item['speed']) if item.get('speed') is not None else '?'
        text = f"{format_clock(item.get('time') or 0)} @ {speed} {units or 'км/ч'}"
    elif mode == MODE_BODYWEIGHT:
        text = f"{item.get('repetitions', '—')} повт."
    else:
        reps = item.get('repetitions')
        if bar:
            text = f"{format_total(item['weight'], bar)} × {reps if reps is not None else '—'}"
        else:
            text = f"{fmt_num(item['weight'])} {units or 'кг'} × {reps if reps is not None else '—'}"
        if mode == MODE_ASSISTED:
            text = f'помощь {text}'
    if item.get('feeling') is not None:
        text += f", {FEELING_ICONS.get(int(item['feeling']), '')}{item['feeling']}"
    return text


# --- a whole workout ---

def summarize_session(log: list[dict]) -> dict:
    """Totals for a finished workout built from ``Database.session_log``."""
    sets = 0
    stages = 0
    volume = 0.0
    distance = 0.0
    feelings: list[int] = []
    stamps: list[datetime] = []
    exercises = 0
    for entry in log:
        if not entry['sets']:
            continue
        exercises += 1
        mode = exercise_mode(entry.get('type'), entry.get('weight_type'), entry.get('cardio_kind'))
        if mode == MODE_BIKE:
            distance += entry.get('distance') or 0
        elif mode == MODE_CARDIO:
            distance += cardio_distance(entry['sets'])
        for item in entry['sets']:
            sets += 1
            if mode in (MODE_CARDIO, MODE_BIKE):
                stages += 1
            if item.get('feeling') is not None:
                feelings.append(item['feeling'])
            if item.get('created_at'):
                stamps.append(datetime.fromisoformat(item['created_at']))
            if mode == MODE_WEIGHT and item.get('weight') is not None:
                volume += item['weight'] * (item.get('repetitions') or 0)
    minutes = None
    if len(stamps) >= 2 and max(stamps) > min(stamps):
        minutes = (max(stamps) - min(stamps)).total_seconds() / 60
    return {
        'exercises': exercises,
        'sets': sets,
        'stages': stages,
        'volume': volume,
        'distance': distance,
        'avg_feeling': sum(feelings) / len(feelings) if feelings else None,
        'minutes': minutes,
    }


def sets_label(total: int, stages: int) -> str:
    """``подходов: 6`` / ``этапов: 5`` / ``подходов: 6 · этапов: 5``."""
    strength = total - stages
    parts = []
    if strength or not stages:
        parts.append(f'подходов: {strength}')
    if stages:
        parts.append(f'этапов: {stages}')
    return ' · '.join(parts)


def format_session_summary(summary: dict) -> str:
    parts = [
        f"упражнений: {summary['exercises']}",
        sets_label(summary['sets'], summary.get('stages') or 0),
    ]
    if summary['volume']:
        parts.append(f"объём: {fmt_num(round(summary['volume']))} кг")
    if summary.get('distance'):
        parts.append(f"дистанция: {summary['distance']:.1f} км")
    if summary['avg_feeling'] is not None:
        parts.append(f"ср. оценка: {summary['avg_feeling']:.1f}")
    if summary['minutes'] is not None:
        parts.append(f"время: {format_duration(summary['minutes'])}")
    return ' · '.join(parts)


# --- attendance and body weight ---

WEEKS_SHOWN = 12


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def weekly_counts(days: list[date], today: date, weeks: int = WEEKS_SHOWN) -> list[tuple[date, int]]:
    """Workouts per ISO week, oldest first; the last item is the current week."""
    first = week_start(today) - timedelta(weeks=weeks - 1)
    counts = {first + timedelta(weeks=index): 0 for index in range(weeks)}
    for day in days:
        monday = week_start(day)
        if monday in counts:
            counts[monday] += 1
    return sorted(counts.items())


def attendance_summary(days: list[date], today: date) -> dict:
    """Visits: totals, rhythm and the streak of weeks with at least one workout."""
    visits = sorted(set(days))
    weekly = weekly_counts(visits, today)
    gaps = [(b - a).days for a, b in zip(visits, visits[1:])]
    visited_weeks = {week_start(day) for day in visits}

    streak = 0
    cursor = week_start(today)
    if cursor not in visited_weeks:  # the current week is still in progress
        cursor -= timedelta(weeks=1)
    while cursor in visited_weeks:
        streak += 1
        cursor -= timedelta(weeks=1)

    month_start = today.replace(day=1)
    return {
        'total': len(visits),
        'last': visits[-1] if visits else None,
        'this_week': weekly[-1][1],
        'this_month': sum(1 for day in visits if day >= month_start),
        'per_week': sum(count for _week, count in weekly) / len(weekly),
        'streak_weeks': streak,
        'avg_gap': median(gaps[-10:]) if gaps else None,  # typical, one long break must not skew it
        'longest_break': max(gaps) if gaps else None,
        'weekly': weekly,
    }


def format_attendance(summary: dict, today: date) -> str:
    if not summary['total']:
        return 'Тренировок пока нет.'
    lines = [
        f"Всего тренировок: <b>{summary['total']}</b> · за этот месяц: <b>{summary['this_month']}</b>"
        f" · на этой неделе: <b>{summary['this_week']}</b>",
        f"В среднем <b>{summary['per_week']:.1f}</b> в неделю за последние {WEEKS_SHOWN} недель",
    ]
    if summary['streak_weeks']:
        lines.append(f"Серия: <b>{summary['streak_weeks']}</b> нед. подряд хотя бы с одной тренировкой")
    if summary['avg_gap'] is not None:
        lines.append(
            f"Обычный перерыв: {fmt_num(summary['avg_gap'])} дн. · самый длинный: {summary['longest_break']} дн."
        )
    return '\n'.join(lines)


def format_body_weight(entries: list[tuple[date, float]], today: date) -> str:
    """``Вес тела: 82.5 кг (12.12) · за 30 дней −1.2 кг``; empty text without measurements."""
    if not entries:
        return ''
    latest_day, latest = entries[-1]
    text = f'Вес тела: <b>{fmt_num(latest)} кг</b> ({latest_day.day:02d}.{latest_day.month:02d})'
    month_ago = [kg for day, kg in entries if day <= latest_day - timedelta(days=30)]
    if month_ago:
        change = round(latest - month_ago[-1], 1)
        if change:
            text += f" · за 30 дней {'+' if change > 0 else '−'}{fmt_num(abs(change))} кг"
    if len(entries) >= 2:
        weights = [kg for _day, kg in entries]
        text += f' · мин {fmt_num(min(weights))} / макс {fmt_num(max(weights))}'
    return text
