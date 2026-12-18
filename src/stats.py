"""Pure statistics helpers: per-exercise progress and workout summaries."""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import date, datetime

from bot_choices import fmt_num


@dataclass(frozen=True)
class DayStat:
    """One exercise on one day.

    ``value`` is the headline metric: heaviest weight for strength (lightest
    assistance for assisted lifts) and the time-weighted average speed for cardio.
    """

    day: date
    sets: int
    value: float | None
    reps: int | None
    volume: float
    avg_feeling: float | None
    minutes: float | None = None


def _get(row, key: str):
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def summarize_days(
    days: list[tuple[str, list]],
    *,
    cardio: bool = False,
    assisted: bool = False,
) -> list[DayStat]:
    """Collapse ``[(iso_date, sets)]`` into one :class:`DayStat` per day."""
    result: list[DayStat] = []
    for iso_day, rows in days:
        if not rows:
            continue
        feelings = [_get(row, 'feeling') for row in rows if _get(row, 'feeling') is not None]
        avg_feeling = sum(feelings) / len(feelings) if feelings else None
        day = date.fromisoformat(iso_day)

        if cardio:
            seconds = sum(_get(row, 'time') or 0 for row in rows)
            weighted = sum((_get(row, 'time') or 0) * (_get(row, 'speed') or 0) for row in rows)
            result.append(DayStat(
                day=day,
                sets=len(rows),
                value=round(weighted / seconds, 2) if seconds else None,
                reps=None,
                volume=0.0,
                avg_feeling=avg_feeling,
                minutes=seconds / 60,
            ))
            continue

        weighted_rows = [row for row in rows if _get(row, 'weight') is not None]
        if not weighted_rows:
            continue
        pick = min if assisted else max
        top_weight = pick(_get(row, 'weight') for row in weighted_rows)
        top_reps = max(
            (_get(row, 'repetitions') or 0)
            for row in weighted_rows
            if _get(row, 'weight') == top_weight
        )
        volume = 0.0 if assisted else sum(
            _get(row, 'weight') * (_get(row, 'repetitions') or 0) for row in weighted_rows
        )
        result.append(DayStat(
            day=day,
            sets=len(rows),
            value=float(top_weight),
            reps=top_reps,
            volume=volume,
            avg_feeling=avg_feeling,
        ))
    return result


def personal_record(stats: list[DayStat], *, assisted: bool = False) -> DayStat | None:
    scored = [item for item in stats if item.value is not None]
    if not scored:
        return None
    return (min if assisted else max)(scored, key=lambda item: item.value)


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
    seconds = max(0, int(seconds))
    return f'{seconds // 60}:{seconds % 60:02d}'


def _day_line(item: DayStat, *, cardio: bool, unit: str) -> str:
    if cardio:
        value = f'{fmt_num(item.value)} км/ч' if item.value is not None else '—'
        text = f'{value}, {fmt_num(round(item.minutes or 0, 1))} мин'
    else:
        text = f'{fmt_num(item.value)} {unit} × {item.reps}'
        text += f' · {item.sets} подх.'
    if item.avg_feeling is not None:
        text += f' · ср. {item.avg_feeling:.1f}'
    return text


def format_progress(
    label: str,
    stats: list[DayStat],
    *,
    cardio: bool = False,
    assisted: bool = False,
    unit: str = 'кг',
    last: int = 5,
) -> str:
    """HTML caption: record, current level, plateau hint and the latest sessions."""
    lines = [f'<b>{html.escape(label)}</b> · тренировок: {len(stats)}']
    if not stats:
        lines.append('Данных пока нет.')
        return '\n'.join(lines)

    record = personal_record(stats, assisted=assisted)
    if record is not None:
        lines.append(
            f'Рекорд: {html.escape(_day_line(record, cardio=cardio, unit=unit))}'
            f' ({record.day.isoformat()})'
        )
    streak = plateau_streak(stats)
    if streak >= 3:
        lines.append(f'⏸ Уже {streak} тренировки подряд на одном уровне.')

    lines.append('')
    for item in stats[-last:][::-1]:
        lines.append(f'{item.day.isoformat()} — {html.escape(_day_line(item, cardio=cardio, unit=unit))}')
    return '\n'.join(lines)


def summarize_session(log: list[dict]) -> dict:
    """Totals for a finished workout built from ``Database.session_log``."""
    sets = 0
    volume = 0.0
    feelings: list[int] = []
    stamps: list[datetime] = []
    exercises = 0
    for entry in log:
        if not entry['sets']:
            continue
        exercises += 1
        assisted = entry.get('weight_type') == 'assisted'
        for item in entry['sets']:
            sets += 1
            if item.get('feeling') is not None:
                feelings.append(item['feeling'])
            if item.get('created_at'):
                stamps.append(datetime.fromisoformat(item['created_at']))
            if item.get('weight') is not None and not assisted:
                volume += item['weight'] * (item.get('repetitions') or 0)
    minutes = None
    if len(stamps) >= 2 and max(stamps) > min(stamps):
        minutes = (max(stamps) - min(stamps)).total_seconds() / 60
    return {
        'exercises': exercises,
        'sets': sets,
        'volume': volume,
        'avg_feeling': sum(feelings) / len(feelings) if feelings else None,
        'minutes': minutes,
    }


def format_session_summary(summary: dict) -> str:
    parts = [
        f"упражнений: {summary['exercises']}",
        f"подходов: {summary['sets']}",
    ]
    if summary['volume']:
        parts.append(f"объём: {fmt_num(round(summary['volume']))} кг")
    if summary['avg_feeling'] is not None:
        parts.append(f"ср. оценка: {summary['avg_feeling']:.1f}")
    if summary['minutes'] is not None:
        parts.append(f"время: {format_duration(summary['minutes'])}")
    return ' · '.join(parts)
