"""
Weight / cardio suggestions based on previous session feelings.

Feeling scale: 1 — тяжело, 3 — в самый раз, 5 — легко.
"""

from .tables.exercises import ASSISTED


def suggest_next(
    previous_sets: list[dict],
    weight_type: str | None,
    weight_step: float | None,
) -> dict | None:
    """
    Build a suggestion from previous sets of the same exercise.

    :param previous_sets: rows ordered by position; each dict may contain
        weight, repetitions, time, speed, units, feeling
    :param weight_type: 'normal', 'assisted', or None for cardio
    :param weight_step: step for strength exercises
    :return: suggested metrics dict, or None if no previous data
    """
    if not previous_sets:
        return None

    last = previous_sets[-1]
    feelings = [row.get('feeling') for row in previous_sets if row.get('feeling') is not None]

    suggestion = {
        'weight': last.get('weight'),
        'repetitions': last.get('repetitions'),
        'time': last.get('time'),
        'speed': last.get('speed'),
        'units': last.get('units'),
        'feeling': last.get('feeling'),
    }

    if suggestion['weight'] is None:
        return suggestion

    step = weight_step if weight_step is not None else 2.5
    all_easy = feelings and all(f >= 4 for f in feelings)
    any_hard = any(f is not None and f <= 2 for f in feelings)

    direction = 0
    if all_easy:
        direction = 1
    elif any_hard:
        direction = -1

    if weight_type == ASSISTED:
        direction = -direction

    if direction != 0:
        next_weight = suggestion['weight'] + direction * step
        suggestion['weight'] = max(0.0, next_weight)

    return suggestion


def adjust_weight(
    weight: float,
    weight_type: str,
    weight_step: float,
    heavier: bool,
) -> float:
    """
    Manually bump weight one step heavier or lighter for the current session.
    """
    step = weight_step if weight_step is not None else 2.5
    if weight_type == ASSISTED:
        delta = -step if heavier else step
    else:
        delta = step if heavier else -step
    return max(0.0, weight + delta)
