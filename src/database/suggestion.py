"""
Next-set suggestions.

Strength feeling scale (reserve of reps): 1 — на пределе, 2 — тяжело, 3 — рабочий,
4 — комфортно, 5 — легко. Whether the planned reps were missed is read from the reps
themselves, not from the feeling. Cardio scale: 1 — не дотянул … 5 — легко мог дольше.

Between workouts the rule is about the *working weight* of the last session (the
heaviest one, the lightest assistance for assisted machines) and the median feeling of
the sets done with it, so one tired last set does not push the weight down:

* up   — median ≥ 4 and no set below 3;
* down — median < 2 (a set that lost 2+ reps against the best one counts as a 1);
* else — the weight stays.

Inside a workout :func:`adapt_in_session` looks at the set just done.
"""

from statistics import median

from .tables.exercises import ASSISTED, BODYWEIGHT

UP, KEEP, DOWN = 1, 0, -1
DEFAULT_STEP = 2.5


def _fmt(value) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else f'{number:g}'


def _effective_feelings(sets: list[dict]) -> list[int]:
    """Feelings of the working sets; a clear drop in reps counts as «на пределе»."""
    reps = [row['repetitions'] for row in sets if row.get('repetitions') is not None]
    best = max(reps) if reps else None
    result = []
    for row in sets:
        feeling = row.get('feeling')
        if feeling is None:
            continue
        shortfall = best is not None and row.get('repetitions') is not None and row['repetitions'] <= best - 2
        result.append(1 if shortfall else feeling)
    return result


def _verdict(feelings: list[int]) -> int:
    if not feelings:
        return KEEP
    centre = median(feelings)
    if centre >= 4 and min(feelings) >= 3:
        return UP
    if centre < 2:
        return DOWN
    return KEEP


def _apply(suggestion: dict, direction: int, weight_type: str | None, step: float) -> bool:
    """Move the suggestion one notch. Returns False when it cannot move."""
    if weight_type == BODYWEIGHT:
        reps = suggestion.get('repetitions') or 0
        moved = max(1, reps + direction)
        suggestion['repetitions'] = moved
        return moved != reps
    weight = suggestion['weight']
    if weight_type == ASSISTED:
        target = max(0.0, weight - direction * step)  # less help is progress
    else:
        target = weight + direction * step
        if target <= 0:  # a normal weight never drops to nothing
            return False
    if target == weight:
        return False
    suggestion['weight'] = target
    return True


def suggest_next(
    previous_sets: list[dict],
    weight_type: str | None,
    weight_step: float | None,
    *,
    stage_index: int | None = None,
) -> dict | None:
    """
    Build a suggestion from the sets of the previous session of the same exercise.

    :param previous_sets: rows ordered by position; each dict may contain
        weight, repetitions, time, speed, units, feeling
    :param weight_type: 'normal', 'assisted', 'bodyweight', or None for cardio
    :param weight_step: step for strength exercises
    :param stage_index: cardio only — number of stages already done today; the
        suggestion repeats the same-numbered stage of the previous session
    :return: suggested metrics dict (with a ``reason`` for strength), or None without history
    """
    if not previous_sets:
        return None

    cardio = previous_sets[-1].get('weight') is None and previous_sets[-1].get('time') is not None
    if cardio:
        if stage_index is not None and 0 <= stage_index < len(previous_sets):
            source = previous_sets[stage_index]
        else:
            source = previous_sets[-1]
        return _as_suggestion(source)

    weights = [row['weight'] for row in previous_sets if row.get('weight') is not None]
    if not weights or weight_type == BODYWEIGHT:
        working = previous_sets
    else:
        top = min(weights) if weight_type == ASSISTED else max(weights)
        working = [row for row in previous_sets if row.get('weight') == top]

    suggestion = _as_suggestion(working[-1])
    if suggestion['weight'] is None:
        return suggestion

    feelings = _effective_feelings(working)
    direction = _verdict(feelings)
    marks = '·'.join(str(value) for value in feelings)
    if weight_type == BODYWEIGHT:
        base = f'{_fmt(suggestion["repetitions"] or 0)} повт.'
    else:
        base = f'{_fmt(suggestion["weight"])} кг'
    step = weight_step if weight_step is not None else DEFAULT_STEP

    moved = direction != KEEP and _apply(suggestion, direction, weight_type, step)
    if not feelings:
        suggestion['reason'] = 'в прошлый раз оценок не было — повторяем'
    elif moved and direction == UP:
        suggestion['reason'] = f'в прошлый раз {base}: оценки {marks} — было легко, прибавляем'
    elif moved:
        suggestion['reason'] = f'в прошлый раз {base}: оценки {marks} — было на пределе, убавляем'
    elif direction == DOWN:
        suggestion['reason'] = f'в прошлый раз {base}: оценки {marks} — легче уже некуда'
    else:
        suggestion['reason'] = f'в прошлый раз {base}: оценки {marks} — оставляем'
    return suggestion


def adapt_in_session(
    last_set: dict, weight_type: str | None, weight_step: float | None
) -> tuple[dict, str] | None:
    """
    Tune the next set by the one just done: very easy → one step up, at the limit → down.

    :return: (changed weight/reps dict, reason) or None when the set was an ordinary one
    """
    feeling = last_set.get('feeling')
    if feeling not in (1, 5) or last_set.get('weight') is None:
        return None
    moved = {'weight': last_set['weight'], 'repetitions': last_set.get('repetitions')}
    direction = UP if feeling == 5 else DOWN
    step = weight_step if weight_step is not None else DEFAULT_STEP
    if not _apply(moved, direction, weight_type, step):
        return None
    if weight_type == BODYWEIGHT:
        what = 'на повтор больше' if direction == UP else 'на повтор меньше'
    else:
        what = 'вес выше' if direction == UP else 'вес ниже'
    lead = 'прошлый подход был лёгким (5)' if direction == UP else 'прошлый подход был на пределе (1)'
    return moved, f'{lead} — {what}'


def _as_suggestion(source: dict) -> dict:
    return {
        'weight': source.get('weight'),
        'repetitions': source.get('repetitions'),
        'time': source.get('time'),
        'speed': source.get('speed'),
        'units': source.get('units'),
        'feeling': source.get('feeling'),
        'level': source.get('level'),
        'rpm_min': source.get('rpm_min'),
        'rpm_max': source.get('rpm_max'),
    }
