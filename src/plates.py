"""Fixed-bar lifts: the user types the plates on one side, the log keeps the whole bar."""

from __future__ import annotations

from bot_choices import fmt_num


def bar_of(exercise) -> float | None:
    bar = getattr(exercise, 'bar_weight', None) if exercise is not None else None
    return float(bar) if bar else None


def to_total(plate: float, bar: float) -> float:
    """Whole bar: the bar plus the same plates on both sides."""
    return round(bar + 2 * float(plate), 2)


def to_plate(total: float, bar: float) -> float:
    """Plates on one side. A total lighter than the bar is shown as no plates."""
    return round(max(0.0, (float(total) - bar) / 2), 2)


def format_total(total: float, bar: float) -> str:
    """``12.5 кг (2 × 2.5 + гриф 7.5)``."""
    plate = to_plate(total, bar)
    return f'{fmt_num(total)} кг (2 × {fmt_num(plate)} + гриф {fmt_num(bar)})'


def plate_step(exercise) -> float:
    step = getattr(exercise, 'weight_step', None)
    return float(step) if step else 1.25
