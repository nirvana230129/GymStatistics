"""The set-logging flow: pick exercise -> weight -> reps -> feeling -> save."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

from bot_choices import (
    feeling_legend_html,
    humanize_error,
    parse_number,
    validate_cardio,
    validate_reps,
    validate_speed,
    validate_strength,
    validate_time,
    validate_weight,
)
from database.database import Database
from database.models import Exercise
from database.tables.exercises import STRENGTH
from handlers.common import (
    ACCEPT_DEFAULT,
    CHOOSE_EXERCISE,
    SET_FEELING,
    SET_WEIGHT,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers.history import show_history_exercise
from handlers.menu import finish_session
from handlers.new_exercise import begin_new_exercise
from handlers.progress import send_exercise_progress
from handlers.prompts import (
    current_exercise,
    current_reference,
    draft,
    open_feeling_prompt,
    open_measure_prompt,
    open_reps_prompt,
    recover,
    remember_exercise,
    reset_draft,
    show_exercise_picker,
    show_next_step,
)
from handlers.settings import show_settings
from handlers.ui import (
    after_set_keyboard,
    exercise_card,
    feeling_keyboard,
    format_set,
    set_dict,
    weight_markup,
)

logger = logging.getLogger(__name__)


def _split_return_to(context) -> tuple[str, int] | None:
    value = context.user_data.get('return_to')
    if not value:
        return None
    workout_date, exercise_id = value.split('|')
    return workout_date, int(exercise_id)


async def choose_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'finish':
        return await finish_session(update, context)
    if data == 'new_exercise':
        return await begin_new_exercise(update, context)
    if data == 'next_exercise':
        return await show_exercise_picker(update, context, db)

    if data.startswith('ex:'):
        exercise = db.get_exercise_by_id(int(data.split(':', 1)[1]))
        if exercise is None:
            return await show_exercise_picker(update, context, db, note='Упражнение не найдено.')
        session_id = context.user_data.get('session_id')
        if session_id is None or db.get_session_by_id(session_id) is None:
            session_id = db.open_session().id
        remember_exercise(context, exercise, session_id)
        context.user_data['editing_set_id'] = None
        context.user_data['return_to'] = None
        return await open_measure_prompt(update, context, exercise)

    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)

    if data == 'settings':
        return await show_settings(update, context)
    if data == 'progress_here':
        await send_exercise_progress(update, context, exercise)
        return await show_next_step(update, context, exercise, fresh=True)
    if data == 'another_set':
        context.user_data['editing_set_id'] = None
        reset_draft(context)
        return await open_measure_prompt(update, context, exercise)
    if data == 'same':
        return await repeat_same(update, context)
    if data == 'dellast':
        return await delete_last(update, context)
    if data == 'fix_last':
        return await fix_last(update, context)
    return CHOOSE_EXERCISE


async def repeat_same(update, context) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = current_reference(db, context, exercise)
    context.user_data['editing_set_id'] = None
    reset_draft(context)
    values = draft(context)
    if exercise.type == STRENGTH:
        if reference.get('weight') is not None and reference.get('repetitions') is not None:
            values['weight'] = float(reference['weight'])
            values['reps'] = int(reference['repetitions'])
            return await open_feeling_prompt(update, context, exercise)
    elif reference.get('time') is not None and reference.get('speed') is not None:
        values['time'] = int(reference['time'])
        values['speed'] = float(reference['speed'])
        return await open_feeling_prompt(update, context, exercise)
    return await open_measure_prompt(update, context, exercise)


async def delete_last(update, context) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    sets = db.get_sets_for_exercise(exercise.name, session_id=context.user_data.get('session_id'))
    if not sets:
        return await show_exercise_picker(update, context, db, note='Удалять нечего.')
    db.delete_set_by_id(sets[-1].id)
    return await show_next_step(
        update, context, exercise,
        ask='Последний подход удалён.',
        empty_note='Подход удалён.',
    )


async def fix_last(update, context) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    sets = db.get_sets_for_exercise(exercise.name, session_id=context.user_data.get('session_id'))
    if not sets:
        return await show_exercise_picker(update, context, db, note='Исправлять нечего.')
    context.user_data['editing_set_id'] = sets[-1].id
    context.user_data['return_to'] = None
    reset_draft(context)
    context.user_data['suggestion'] = set_dict(sets[-1])
    context.user_data['today_sets'] = [set_dict(row) for row in sets]
    return await open_measure_prompt(update, context, exercise)


# --- weight / time ---

async def _reprompt_measure(update, context, exercise: Exercise, message: str) -> int:
    reference = context.user_data.get('suggestion') or {}
    await show(
        update, context,
        exercise_card(context, exercise, esc(message)),
        weight_markup(reference, exercise.type == STRENGTH),
    )
    return SET_WEIGHT


async def on_weight_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)

    if data == 'settings':
        return await show_settings(update, context)
    if data == 'back_after':
        target = _split_return_to(context)
        if target:
            return await show_history_exercise(update, context, *target)
        return await show_next_step(update, context, exercise)

    _prefix, raw = data.split(':', 1)
    if exercise.type == STRENGTH:
        draft(context)['weight'] = float(raw)
    else:
        draft(context)['time'] = int(float(raw))
    return await open_reps_prompt(update, context, exercise)


async def receive_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = context.user_data.get('suggestion') or {}
    is_strength = exercise.type == STRENGTH

    if text.lower() in ACCEPT_DEFAULT:
        value = reference.get('weight') if is_strength else reference.get('time')
        if value is None:
            return await _reprompt_measure(update, context, exercise, 'Нет предложения. Введи число.')
    else:
        value = parse_number(text)
        if value is None:
            return await _reprompt_measure(update, context, exercise, 'Нужно число.')

    error = validate_weight(value) if is_strength else validate_time(value)
    if error:
        return await _reprompt_measure(update, context, exercise, error)
    if is_strength:
        draft(context)['weight'] = float(value)
    else:
        draft(context)['time'] = int(value)
    return await open_reps_prompt(update, context, exercise)


# --- reps / speed ---

async def on_reps_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    if query.data == 'back_weight':
        return await open_measure_prompt(update, context, exercise)
    _prefix, raw = query.data.split(':', 1)
    if exercise.type == STRENGTH:
        draft(context)['reps'] = int(float(raw))
    else:
        draft(context)['speed'] = float(raw)
    return await open_feeling_prompt(update, context, exercise)


async def receive_reps(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = context.user_data.get('suggestion') or {}
    is_strength = exercise.type == STRENGTH

    if text.lower() in ACCEPT_DEFAULT:
        value = reference.get('repetitions') if is_strength else reference.get('speed')
        if value is None:
            return await open_reps_prompt(update, context, exercise, 'Нет предложения. Введи число.')
    else:
        value = parse_number(text)
        if value is None:
            return await open_reps_prompt(update, context, exercise, 'Нужно число.')

    error = validate_reps(value) if is_strength else validate_speed(value)
    if error:
        return await open_reps_prompt(update, context, exercise, error)
    if is_strength:
        draft(context)['reps'] = int(value)
    else:
        draft(context)['speed'] = float(value)
    return await open_feeling_prompt(update, context, exercise)


# --- feeling and saving ---

async def receive_feeling_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    if query.data == 'back_reps':
        exercise = current_exercise(context)
        if exercise is None:
            return await recover(update, context)
        return await open_reps_prompt(update, context, exercise)
    return await save_set(update, context, int(query.data.split(':', 1)[1]))


async def receive_feeling_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    if text.lower() in ACCEPT_DEFAULT:
        feeling = int(draft(context).get('feeling_default', 3))
    else:
        try:
            feeling = int(text)
        except ValueError:
            feeling = 0
        if not 1 <= feeling <= 5:
            await show(
                update, context,
                exercise_card(context, exercise, f'Нужно число от 1 до 5.\n{feeling_legend_html()}'),
                feeling_keyboard(),
            )
            return SET_FEELING
    return await save_set(update, context, feeling)


def _write_set(db: Database, context, exercise: Exercise, feeling: int, units: str) -> str:
    """Insert or update the drafted set and return the confirmation title."""
    values = draft(context)
    if exercise.type == STRENGTH:
        fields = {'weight': values['weight'], 'repetitions': values['reps']}
    else:
        fields = {'time': values['time'], 'speed': values['speed']}
    editing = context.user_data.get('editing_set_id')
    if editing:
        db.update_set_by_id(editing, units=units, feeling=feeling, **fields)
        return 'Подход исправлен'
    db.add_set(
        exercise.name,
        units=units,
        feeling=feeling,
        session_id=context.user_data.get('session_id'),
        **fields,
    )
    return 'Подход записан'


async def save_set(update, context, feeling: int) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    is_strength = exercise.type == STRENGTH
    values = draft(context)
    reference = context.user_data.get('suggestion') or {}

    needed = ('weight', 'reps') if is_strength else ('time', 'speed')
    if any(values.get(key) is None for key in needed):
        return await open_measure_prompt(update, context, exercise)

    error = (
        validate_strength(values['weight'], values['reps'])
        if is_strength else validate_cardio(values['time'], values['speed'])
    )
    if error:
        await show(update, context, exercise_card(context, exercise, error), feeling_keyboard())
        return SET_FEELING

    units = reference.get('units') or ('kg' if is_strength else 'kph')
    try:
        title = _write_set(db, context, exercise, feeling, units)
    except Exception as exc:
        logger.exception('Failed to save set')
        await show(
            update, context,
            exercise_card(context, exercise, esc(humanize_error(exc))),
            feeling_keyboard(),
        )
        return SET_FEELING

    context.user_data['editing_set_id'] = None
    reset_draft(context)
    target = _split_return_to(context)
    if target:
        context.user_data['return_to'] = None
        return await show_history_exercise(update, context, *target, title)

    current_reference(db, context, exercise)
    last = context.user_data['today_sets'][-1]
    ask = f'✅ <b>{title}</b> #{len(context.user_data["today_sets"])}\n{esc(format_set(last))}'
    await show(update, context, exercise_card(context, exercise, ask), after_set_keyboard())
    return CHOOSE_EXERCISE
