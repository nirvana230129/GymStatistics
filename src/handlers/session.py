"""The set-logging flow: pick exercise -> weight -> reps -> feeling -> save.

Cardio uses the same screens: time -> speed -> reserve, and a set is called a "stage".
Bodyweight exercises skip the weight and start at the reps.
"""

from __future__ import annotations

import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot_choices import (
    humanize_error,
    parse_number,
    parse_rpm,
    validate_cardio,
    validate_level,
    validate_reps,
    validate_speed,
    validate_strength,
    validate_time,
    validate_weight,
)
from plates import bar_of, to_total
from database.database import Database
from database.models import Exercise
from duration import parse_duration
from handlers.common import (
    ACCEPT_DEFAULT,
    CHOOSE_EXERCISE,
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
    logging_session_id,
    open_distance_prompt,
    open_feeling_prompt,
    open_measure_prompt,
    open_reps_prompt,
    open_rpm_prompt,
    recover,
    remember_exercise,
    reset_draft,
    show_exercise_picker,
    show_next_step,
)
from handlers.settings import show_settings
from handlers.ui import after_set_keyboard, exercise_card, format_set, is_cardio_mode, mode_of, set_dict, terms_for
from stats import MODE_BIKE, MODE_BODYWEIGHT, MODE_CARDIO, set_progress_note, summarize_days

logger = logging.getLogger(__name__)

NOT_A_NUMBER = 'Не понял «{text}». Нужно число.'
NOT_A_DURATION = 'Не понял «{text}». Примеры: 3 (минуты), 1:30, 45с.'


def _split_return_to(context) -> tuple[str, int] | None:
    value = context.user_data.get('return_to')
    if not value:
        return None
    workout_date, exercise_id = value.split('|')
    return workout_date, int(exercise_id)


def _short(text: str, limit: int = 20) -> str:
    return text if len(text) <= limit else text[:limit] + '…'


async def choose_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'finish':
        return await finish_session(update, context)
    if data == 'new_exercise':
        return await begin_new_exercise(update, context, origin='workout')
    if data == 'next_exercise':
        return await show_exercise_picker(update, context, db)
    if data in ('tplmore', 'tplless'):
        context.user_data['tpl_all'] = data == 'tplmore'
        return await show_exercise_picker(update, context, db)

    if data.startswith('ex:'):
        exercise = db.get_exercise_by_id(int(data.split(':', 1)[1]))
        if exercise is None or exercise.archived:
            return await show_exercise_picker(update, context, db, note='Тренажёр не найден.')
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
        context.user_data['settings_origin'] = 'workout'
        return await show_settings(update, context)
    if data == 'progress_here':
        await send_exercise_progress(update, context, exercise)
        return await show_next_step(update, context, exercise, fresh=True)
    if data == 'bikedist':
        return await begin_distance(update, context)
    if data in ('rest:cycle', 'rest:off'):
        from rest_timer import cycle_rest, start_rest, stop_rest
        if data == 'rest:off':
            stop_rest(context)
        else:
            cycle_rest(context)
        exercise = current_exercise(context)
        if exercise is None:
            return await recover(update, context)
        state = await show_next_step(update, context, exercise)
        if data != 'rest:off' and context.user_data.get('today_sets'):
            start_rest(context, exercise, 'Отдых.')
        return state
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
    mode = mode_of(exercise)
    if mode == MODE_BIKE:
        if reference.get('time') is not None and reference.get('level') is not None and reference.get('rpm_min'):
            values['time'] = int(reference['time'])
            values['level'] = float(reference['level'])
            values['rpm_min'] = int(reference['rpm_min'])
            values['rpm_max'] = int(reference.get('rpm_max') or reference['rpm_min'])
            return await open_feeling_prompt(update, context, exercise)
    elif mode == MODE_CARDIO:
        if reference.get('time') is not None and reference.get('speed') is not None:
            values['time'] = int(reference['time'])
            values['speed'] = float(reference['speed'])
            return await open_feeling_prompt(update, context, exercise)
    elif mode == MODE_BODYWEIGHT:
        if reference.get('repetitions') is not None:
            values['weight'] = 0.0
            values['reps'] = int(reference['repetitions'])
            return await open_feeling_prompt(update, context, exercise)
    elif reference.get('weight') is not None and reference.get('repetitions') is not None:
        values['weight'] = float(reference['weight'])
        values['reps'] = int(reference['repetitions'])
        return await open_feeling_prompt(update, context, exercise)
    return await open_measure_prompt(update, context, exercise)


async def delete_last(update, context) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    terms = terms_for(exercise)
    sets = db.get_sets_for_exercise(exercise.name, session_id=logging_session_id(context))
    if not sets:
        return await show_exercise_picker(update, context, db, note=terms.nothing_to_delete)
    db.delete_set_by_id(sets[-1].id)
    return await show_next_step(
        update, context, exercise,
        ask=terms.deleted_last,
        empty_note=terms.deleted,
    )


async def fix_last(update, context) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    sets = db.get_sets_for_exercise(exercise.name, session_id=logging_session_id(context))
    if not sets:
        return await show_exercise_picker(update, context, db, note=terms_for(exercise).nothing_to_fix)
    context.user_data['editing_set_id'] = sets[-1].id
    context.user_data['return_to'] = None
    reset_draft(context)
    context.user_data['suggestion'] = set_dict(sets[-1])
    context.user_data['today_sets'] = [set_dict(row) for row in sets]
    return await open_measure_prompt(update, context, exercise)


async def _leave_input(update, context, exercise: Exercise) -> int:
    """The "back" button of the first prompt: to the history card or the after-set screen."""
    target = _split_return_to(context)
    if target:
        context.user_data['return_to'] = None
        context.user_data.pop('add_to_session', None)
        return await show_history_exercise(update, context, *target)
    context.user_data['editing_set_id'] = None
    return await show_next_step(update, context, exercise)


# --- weight / time ---

async def on_weight_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)

    if data == 'settings':
        context.user_data['settings_origin'] = 'workout'
        return await show_settings(update, context)
    if data == 'back_after':
        return await _leave_input(update, context, exercise)

    if data == 'plan':
        reference = context.user_data.get('suggestion') or {}
        mode = mode_of(exercise)
        ready = (
            reference.get('level') is not None and reference.get('rpm_min')
            if mode == MODE_BIKE else reference.get('speed') is not None
        )
        if reference.get('time') is None or not ready:
            return await open_measure_prompt(update, context, exercise)
        values = draft(context)
        values['time'] = int(reference['time'])
        if mode == MODE_BIKE:
            values['level'] = float(reference['level'])
            values['rpm_min'] = int(reference['rpm_min'])
            values['rpm_max'] = int(reference.get('rpm_max') or reference['rpm_min'])
        else:
            values['speed'] = float(reference['speed'])
        return await open_feeling_prompt(update, context, exercise)

    _prefix, raw = data.split(':', 1)
    if is_cardio_mode(mode_of(exercise)):
        draft(context)['time'] = int(float(raw))
    else:
        entered = float(raw)
        bar = bar_of(exercise)
        draft(context)['weight'] = to_total(entered, bar) if bar else entered
    return await open_reps_prompt(update, context, exercise)


async def receive_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = context.user_data.get('suggestion') or {}
    cardio = is_cardio_mode(mode_of(exercise))

    if text.lower() in ACCEPT_DEFAULT:
        value = reference.get('time') if cardio else reference.get('weight')
        if value is None:
            return await open_measure_prompt(update, context, exercise, 'Нет предложения. Введи значение.')
        if not cardio and bar_of(exercise):
            draft(context)['weight'] = float(value)  # the suggestion is already the whole bar
            return await open_reps_prompt(update, context, exercise)
    elif cardio:
        value = parse_duration(text)
        if value is None:
            return await open_measure_prompt(update, context, exercise, NOT_A_DURATION.format(text=_short(text)))
    else:
        value = parse_number(text)
        if value is None:
            return await open_measure_prompt(update, context, exercise, NOT_A_NUMBER.format(text=_short(text)))

    error = validate_time(value) if cardio else validate_weight(value)
    if error:
        return await open_measure_prompt(update, context, exercise, error)
    if cardio:
        draft(context)['time'] = int(value)
    else:
        bar = bar_of(exercise)
        draft(context)['weight'] = to_total(value, bar) if bar else float(value)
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
    if query.data == 'back_after':
        return await _leave_input(update, context, exercise)
    _prefix, raw = query.data.split(':', 1)
    mode = mode_of(exercise)
    if mode == MODE_BIKE:
        draft(context)['level'] = float(raw)
        return await open_rpm_prompt(update, context, exercise)
    if mode == MODE_CARDIO:
        draft(context)['speed'] = float(raw)
    else:
        draft(context)['reps'] = int(float(raw))
    return await open_feeling_prompt(update, context, exercise)


async def receive_reps(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = context.user_data.get('suggestion') or {}
    mode = mode_of(exercise)

    if text.lower() in ACCEPT_DEFAULT:
        if mode == MODE_BIKE:
            value = reference.get('level')
        elif mode == MODE_CARDIO:
            value = reference.get('speed')
        else:
            value = reference.get('repetitions')
        if value is None:
            return await open_reps_prompt(update, context, exercise, 'Нет предложения. Введи значение.')
    else:
        value = parse_number(text)
        if value is None:
            return await open_reps_prompt(update, context, exercise, NOT_A_NUMBER.format(text=_short(text)))

    if mode == MODE_BIKE:
        error = validate_level(value)
    elif mode == MODE_CARDIO:
        error = validate_speed(value)
    else:
        error = validate_reps(value)
    if error:
        return await open_reps_prompt(update, context, exercise, error)
    if mode == MODE_BIKE:
        draft(context)['level'] = float(value)
        return await open_rpm_prompt(update, context, exercise)
    if mode == MODE_CARDIO:
        draft(context)['speed'] = float(value)
    else:
        draft(context)['reps'] = int(value)
    return await open_feeling_prompt(update, context, exercise)


# --- feeling and saving ---

async def receive_feeling_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    if query.data == 'back_reps':
        if mode_of(exercise) == MODE_BIKE:
            return await open_rpm_prompt(update, context, exercise)
        return await open_reps_prompt(update, context, exercise)
    if query.data == 'legend':
        values = draft(context)
        values['legend'] = not values.get('legend')
        return await open_feeling_prompt(update, context, exercise)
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
            return await open_feeling_prompt(update, context, exercise, 'Нужно число от 1 до 5.')
    return await save_set(update, context, feeling)


def _write_set(db: Database, context, exercise: Exercise, feeling: int, units: str) -> str:
    """Insert or update the drafted set and return the confirmation title."""
    values = draft(context)
    mode = mode_of(exercise)
    if mode == MODE_BIKE:
        fields = {
            'time': values['time'], 'level': values['level'],
            'rpm_min': values['rpm_min'], 'rpm_max': values.get('rpm_max') or values['rpm_min'],
        }
    elif mode == MODE_CARDIO:
        fields = {'time': values['time'], 'speed': values['speed']}
    elif mode == MODE_BODYWEIGHT:
        fields = {'weight': 0.0, 'repetitions': values['reps']}
    else:
        fields = {'weight': values['weight'], 'repetitions': values['reps']}
    terms = terms_for(exercise)
    editing = context.user_data.get('editing_set_id')
    if editing:
        db.update_set_by_id(editing, units=units, feeling=feeling, **fields)
        return terms.fixed
    db.add_set(
        exercise.name,
        units=units,
        feeling=feeling,
        session_id=logging_session_id(context),
        **fields,
    )
    return terms.recorded


def _progress_note(db: Database, context, exercise: Exercise) -> str | None:
    """Record / change against earlier workouts for the set that was just saved."""
    if context.user_data.get('add_to_session'):
        return None
    session = db.get_session_by_id(context.user_data.get('session_id') or -1)
    mode = mode_of(exercise)
    if session is None or is_cardio_mode(mode):
        return None
    days = [
        (day, rows) for day, rows in db.exercise_history(exercise.id) if day < session.date
    ]
    prior = summarize_days(days, mode=mode)
    last = context.user_data['today_sets'][-1]
    return set_progress_note(prior, mode, last.get('weight'), last.get('repetitions'))


async def save_set(update, context, feeling: int) -> int:
    db = get_db(context)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    mode = mode_of(exercise)
    values = draft(context)
    reference = context.user_data.get('suggestion') or {}

    needed = {
        MODE_CARDIO: ('time', 'speed'),
        MODE_BIKE: ('time', 'level', 'rpm_min'),
        MODE_BODYWEIGHT: ('reps',),
    }.get(mode, ('weight', 'reps'))
    if any(values.get(key) is None for key in needed):
        return await open_measure_prompt(update, context, exercise)

    if mode == MODE_BIKE:
        error = validate_time(values['time']) or validate_level(values['level'])
    elif mode == MODE_CARDIO:
        error = validate_cardio(values['time'], values['speed'])
    elif mode == MODE_BODYWEIGHT:
        error = validate_reps(values['reps'])
    else:
        error = validate_strength(values['weight'], values['reps'])
    if error:
        return await open_feeling_prompt(update, context, exercise, error)

    units = None if mode == MODE_BIKE else (reference.get('units') or ('kph' if mode == MODE_CARDIO else 'kg'))
    try:
        title = _write_set(db, context, exercise, feeling, units)
    except Exception as exc:
        logger.exception('Failed to save set')
        return await open_feeling_prompt(update, context, exercise, humanize_error(exc))

    was_editing = bool(context.user_data.get('editing_set_id'))
    context.user_data['editing_set_id'] = None
    reset_draft(context)
    target = _split_return_to(context)
    if target:
        context.user_data['return_to'] = None
        context.user_data.pop('add_to_session', None)
        return await show_history_exercise(update, context, *target, title)

    current_reference(db, context, exercise)
    last = context.user_data['today_sets'][-1]
    ask = f'✅ <b>{title}</b> #{len(context.user_data["today_sets"])}\n{esc(format_set(last, exercise))}'
    note = None if was_editing else _progress_note(db, context, exercise)
    if note:
        ask += f'\n{esc(note)}'
    from rest_timer import rest_button_label, start_rest
    label = None if is_cardio_mode(mode) else rest_button_label(context)
    await show(update, context, exercise_card(context, exercise, ask), after_set_keyboard(exercise, rest_label=label))
    if not was_editing and not is_cardio_mode(mode):
        start_rest(context, exercise, ask)
    return CHOOSE_EXERCISE


async def on_rpm_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    if query.data == 'back_reps':
        return await open_reps_prompt(update, context, exercise)
    parsed = parse_rpm(query.data.split(':', 1)[1])
    if parsed is None:
        return await open_rpm_prompt(update, context, exercise, 'Не понял обороты.')
    draft(context)['rpm_min'], draft(context)['rpm_max'] = parsed
    return await open_feeling_prompt(update, context, exercise)


async def receive_rpm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    reference = context.user_data.get('suggestion') or {}
    if text.lower() in ACCEPT_DEFAULT:
        if reference.get('rpm_min') is None:
            return await open_rpm_prompt(update, context, exercise, 'Нет предложения. Введи обороты.')
        parsed = (int(reference['rpm_min']), int(reference.get('rpm_max') or reference['rpm_min']))
    else:
        parsed = parse_rpm(text)
        if parsed is None:
            return await open_rpm_prompt(update, context, exercise, 'Нужно число или диапазон: 62 или 60-65.')
    draft(context)['rpm_min'], draft(context)['rpm_max'] = parsed
    return await open_feeling_prompt(update, context, exercise)


async def begin_distance(update, context) -> int:
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    return await open_distance_prompt(update, context, exercise)


async def distance_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await safe_answer(update.callback_query)
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    return await show_next_step(update, context, exercise)


async def receive_distance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    if text.lower() in ACCEPT_DEFAULT or text in ('-', 'пропустить'):
        return await show_next_step(update, context, exercise)
    value = parse_number(text)
    if value is None or value <= 0 or value > 200:
        return await open_distance_prompt(update, context, exercise, 'Нужно число километров, например 4.67.')
    session_id = logging_session_id(context)
    if session_id is not None:
        get_db(context).set_schedule_distance(session_id, exercise.id, round(value, 2))
    return await show_next_step(update, context, exercise, ask=f'Дистанция {value:.2f} км записана.')
