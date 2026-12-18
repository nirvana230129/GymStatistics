"""Screens of the logging wizard: each function renders one step and returns its state."""

from __future__ import annotations

from datetime import datetime

from telegram import Update
from telegram.ext import ContextTypes

from bot_choices import feeling_legend_html, fmt_num, format_feeling, reference_metrics
from database.database import Database
from database.models import Exercise
from database.tables.exercises import STRENGTH
from handlers.common import (
    CHOOSE_EXERCISE,
    SET_FEELING,
    SET_REPS,
    SET_WEIGHT,
    esc,
    get_db,
    show,
)
from handlers.ui import (
    after_set_keyboard,
    build_exercise_picker,
    exercise_card,
    feeling_keyboard,
    format_set,
    main_keyboard,
    reps_markup,
    set_dict,
    weight_markup,
)
from stats import format_rest

REST_NOTE_MAX_SECONDS = 30 * 60


# --- per-conversation state ---

def draft(context: ContextTypes.DEFAULT_TYPE) -> dict:
    """The set being entered: weight/reps (strength) or time/speed (cardio)."""
    return context.user_data.setdefault('draft', {})


def reset_draft(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data['draft'] = {}


def remember_exercise(context, exercise: Exercise, session_id: int | None) -> None:
    context.user_data['exercise_id'] = exercise.id
    reset_draft(context)
    if session_id is not None:
        context.user_data['session_id'] = session_id


def current_exercise(context) -> Exercise | None:
    exercise_id = context.user_data.get('exercise_id')
    if exercise_id is None:
        return None
    return get_db(context).get_exercise_by_id(exercise_id)


def current_reference(db: Database, context, exercise: Exercise, weight_override=None) -> dict:
    """Compute the suggested next set and cache today's/previous sets for the card."""
    session_id = context.user_data.get('session_id')
    current_rows = db.get_sets_for_exercise(exercise.name, session_id=session_id)
    current_last = set_dict(current_rows[-1]) if current_rows else None
    suggestion = db.get_suggestion(exercise.name, session_id=session_id) or {}
    previous = db.get_previous_sets(exercise.name, before_session_id=session_id)
    previous_last = previous[-1] if previous else None
    reference = reference_metrics(current_last, suggestion, previous_last, weight_override)
    context.user_data['suggestion'] = reference
    context.user_data['today_sets'] = [set_dict(row) for row in current_rows]
    context.user_data['previous_last'] = previous_last
    return reference


# --- screens ---

async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> None:
    db = get_db(context)
    open_session = db.get_open_session()
    text = (
        '<b>GymStatistics</b>\n'
        'После подхода спросит <b>как прошло</b> (1–5):\n'
        f'{feeling_legend_html()}'
    )
    if open_session:
        text += f'\n\nОткрыта тренировка <code>{esc(open_session.date)}</code>.'
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, main_keyboard(open_session is not None))


async def show_exercise_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    note: str | None = None,
    *,
    fresh: bool = False,
) -> int:
    text, markup, _ids = build_exercise_picker(db.get_all_exercises())
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, markup, fresh=fresh)
    return CHOOSE_EXERCISE


async def show_next_step(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    exercise: Exercise,
    ask: str = 'Что дальше?',
    *,
    empty_note: str | None = None,
    fresh: bool = False,
) -> int:
    """After-set card when the exercise has sets today, the picker otherwise."""
    db = get_db(context)
    current_reference(db, context, exercise)
    if context.user_data.get('today_sets'):
        await show(update, context, exercise_card(context, exercise, ask), after_set_keyboard(), fresh=fresh)
        return CHOOSE_EXERCISE
    return await show_exercise_picker(update, context, db, note=empty_note, fresh=fresh)


async def recover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """The remembered exercise is gone (e.g. deleted): start over from the picker."""
    return await show_exercise_picker(update, context, get_db(context), note='Тренажёр не выбран.')


def _rest_note(db: Database, context) -> str | None:
    if context.user_data.get('editing_set_id'):
        return None
    session_id = context.user_data.get('session_id')
    if session_id is None:
        return None
    last = db.last_set_time(session_id)
    if last is None:
        return None
    seconds = (datetime.now() - last).total_seconds()
    if not 0 <= seconds <= REST_NOTE_MAX_SECONDS:
        return None
    return f'⏱ Отдых: {format_rest(seconds)}'


async def open_measure_prompt(update, context, exercise: Exercise) -> int:
    db = get_db(context)
    if context.user_data.get('editing_set_id'):
        reference = context.user_data.get('suggestion') or {}
    else:
        reference = current_reference(db, context, exercise)
    is_strength = exercise.type == STRENGTH
    if is_strength:
        ask = '<b>Вес, кг.</b> Кнопка или число.'
        if reference.get('weight') is not None:
            ask += f' Середина — {esc(fmt_num(reference["weight"]))}'
    else:
        ask = '<b>Время, сек.</b> Кнопка или число.'
    rest = _rest_note(db, context)
    if rest:
        ask = f'{rest}\n\n{ask}'
    await show(update, context, exercise_card(context, exercise, ask), weight_markup(reference, is_strength))
    return SET_WEIGHT


async def open_reps_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    reference = context.user_data.get('suggestion') or {}
    is_strength = exercise.type == STRENGTH
    if is_strength:
        chosen = draft(context).get('weight', reference.get('weight'))
        ask = '<b>Повторения.</b> Кнопка или число.'
        if chosen is not None:
            ask = f'<b>{esc(fmt_num(chosen))} кг</b>\n{ask}'
        if reference.get('repetitions') is not None:
            ask += f' Середина — {esc(reference["repetitions"])}'
    else:
        ask = '<b>Скорость.</b> Кнопка или число.'
    if note:
        ask = f'{esc(note)}\n\n{ask}'
    await show(update, context, exercise_card(context, exercise, ask), reps_markup(reference, is_strength))
    return SET_REPS


async def open_feeling_prompt(update, context, exercise: Exercise) -> int:
    reference = context.user_data.get('suggestion') or {}
    values = draft(context)
    is_strength = exercise.type == STRENGTH
    # Only the fields of this exercise type: stale values of another type must not leak in.
    if is_strength:
        chosen = {
            'weight': values.get('weight', reference.get('weight')),
            'repetitions': values.get('reps', reference.get('repetitions')),
        }
    else:
        chosen = {
            'time': values.get('time', reference.get('time')),
            'speed': values.get('speed', reference.get('speed')),
        }
    chosen['units'] = reference.get('units') or ('kg' if is_strength else 'kph')
    default_feeling = reference.get('feeling') or 3
    values['feeling_default'] = default_feeling
    ask = (
        f'<b>{esc(format_set(chosen))}</b>\n\n'
        f'<b>Как прошло?</b> По умолчанию {format_feeling(default_feeling)}.\n'
        f'{feeling_legend_html()}'
    )
    await show(update, context, exercise_card(context, exercise, ask), feeling_keyboard())
    return SET_FEELING
