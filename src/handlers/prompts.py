"""Screens of the logging wizard: each function renders one step and returns its state."""

from __future__ import annotations

from datetime import date, datetime

from telegram import Update
from telegram.ext import ContextTypes

from bot_choices import feeling_legend_html, fmt_num, format_feeling, reference_metrics
from dates import relative_label, short_label
from database.database import Database
from database.models import Exercise
from database.suggestion import adapt_in_session
from duration import format_clock
from handlers.common import (
    CHOOSE_EXERCISE,
    SET_DISTANCE,
    SET_FEELING,
    SET_REPS,
    SET_RPM,
    SET_WEIGHT,
    esc,
    get_db,
    show,
)
from handlers.ui import (
    after_set_keyboard,
    build_workout_picker,
    exercise_card,
    feeling_keyboard,
    format_set,
    main_keyboard,
    mode_of,
    reps_markup,
    rpm_markup,
    set_dict,
    weight_markup,
)
from handlers.ui import is_cardio_mode
from plates import bar_of, to_plate
from stats import MODE_ASSISTED, MODE_BODYWEIGHT, MODE_BIKE, MODE_CARDIO, format_rest, sets_label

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


def logging_session_id(context) -> int | None:
    """The workout being written: a past day opened from history, else the active one."""
    return context.user_data.get('add_to_session') or context.user_data.get('session_id')


def current_reference(db: Database, context, exercise: Exercise, weight_override=None) -> dict:
    """Compute the suggested next set and cache today's/previous sets for the card."""
    session_id = logging_session_id(context)
    cardio = is_cardio_mode(mode_of(exercise))
    current_rows = db.get_sets_for_exercise(exercise.name, session_id=session_id)
    current_last = set_dict(current_rows[-1]) if current_rows else None
    stage = len(current_rows)
    suggestion = db.get_suggestion(
        exercise.name, session_id=session_id, stage_index=stage if cardio else None
    ) or {}
    previous = db.get_previous_sets(exercise.name, before_session_id=session_id)
    previous_last = previous[-1] if previous else None
    # Cardio plan: stage n of the previous workout beats "repeat what I just did".
    plan_wins = cardio and stage < len(previous)
    reference = reference_metrics(
        current_last, suggestion, previous_last, weight_override, plan_wins=plan_wins
    )
    reason = None
    if not cardio and weight_override is None:
        if current_last is None:
            reason = suggestion.get('reason')
        else:
            step = exercise.weight_step
            if bar_of(exercise) and step:
                step = step * 2
            adapted = adapt_in_session(current_last, exercise.weight_type, step)
            if adapted:
                moved, reason = adapted
                key = 'repetitions' if mode_of(exercise) == MODE_BODYWEIGHT else 'weight'
                reference[key] = moved[key]
    if reason:
        reference['reason'] = reason
    context.user_data['suggestion'] = reference
    context.user_data['today_sets'] = [set_dict(row) for row in current_rows]
    context.user_data['previous_sets'] = previous
    return reference


# --- screens ---

async def show_main_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    note: str | None = None,
    *,
    fresh: bool = False,
    replace: bool = False,
) -> None:
    db = get_db(context)
    open_session = db.get_open_session()
    today = date.today()
    lines = ['<b>GymStatistics</b>']

    days = db.get_all_dates()
    if open_session:
        opened = date.fromisoformat(open_session.date)
        lines.append(f'▶️ Идёт тренировка: <b>{esc(short_label(opened))}</b> ({relative_label(opened, today)})')
        days = [item for item in days if item < opened]
    if days:
        last = days[-1]
        lines.append(f'Последняя: <b>{esc(short_label(last))}</b> · {relative_label(last, today)}')
    elif not open_session:
        lines.append('Тренировок пока нет.')

    text = '\n'.join(lines)
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, main_keyboard(open_session is not None), fresh=fresh, replace=replace)


async def show_exercise_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    note: str | None = None,
    *,
    fresh: bool = False,
) -> int:
    """The workout screen: every machine in the usual order, done ones ticked."""
    session = db.get_session_by_id(context.user_data.get('session_id') or -1)
    counts = db.set_counts(session.id) if session else {}
    header = '<b>Выбери тренажёр</b>'
    template_items = None
    if session:
        day = date.fromisoformat(session.date)
        title = f'Тренировка {short_label(day)}'
        if day != date.today():
            title += ' · задним числом'
        template_id = db.session_template_id(session.id)
        template = db.get_template(template_id) if template_id is not None else None
        if template is not None:
            template_items = db.template_exercises(template.id)
            title += f' · {template.name}'
        header = f'<b>{esc(title)}</b>'
        if counts:
            sets = sum(counts.values())
            stages = 0
            for exercise_id, count in counts.items():
                item = db.get_exercise_by_id(exercise_id)
                if item is not None and item.type == 'cardio':
                    stages += count
            header += f'\nСделано: {len(counts)} упр. · {sets_label(sets, stages)}'
        header += '\nВыбери тренажёр.'
    text, markup = build_workout_picker(
        db.get_all_exercises(), db.typical_order(), counts, header=header, note=note,
        template=template_items, show_all=bool(context.user_data.get('tpl_all')),
    )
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
        await show(update, context, exercise_card(context, exercise, ask), after_set_keyboard(exercise), fresh=fresh)
        return CHOOSE_EXERCISE
    return await show_exercise_picker(update, context, db, note=empty_note, fresh=fresh)


async def recover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """The remembered exercise is gone (e.g. deleted): start over from the picker."""
    return await show_exercise_picker(update, context, get_db(context), note='Тренажёр не выбран.')


def _rest_note(db: Database, context) -> str | None:
    if context.user_data.get('editing_set_id'):
        return None
    if context.user_data.get('add_to_session'):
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


def _reason(reference: dict) -> str:
    reason = reference.get('reason')
    return f'\n<i>💡 {esc(reason)}</i>' if reason else ''


def _warn(note: str | None) -> str:
    return f'⚠️ {esc(note)}\n\n' if note else ''


async def open_measure_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    db = get_db(context)
    editing = bool(context.user_data.get('editing_set_id'))
    if editing:
        reference = context.user_data.get('suggestion') or {}
    else:
        reference = current_reference(db, context, exercise)
    mode = mode_of(exercise)

    if mode == MODE_BODYWEIGHT:
        # Nothing to weigh: the weight is stored as 0 and only the reps are asked.
        draft(context)['weight'] = 0.0
        return await open_reps_prompt(update, context, exercise, note)

    if is_cardio_mode(mode):
        number = len(context.user_data.get('today_sets') or []) + (0 if editing else 1)
        title = 'Время этапа' if editing else f'Этап {number} · время'
        ask = f'<b>{title}</b>\n<i>3 — минуты · 1:30 — м:сс · 45с — секунды</i>'
    elif mode == MODE_ASSISTED:
        ask = '<b>Помощь (противовес), кг</b>'
    elif bar_of(exercise):
        ask = f'<b>Блин на сторону, кг</b>\n<i>Гриф {fmt_num(bar_of(exercise))} кг, в журнал пойдёт весь вес.</i>'
    else:
        ask = '<b>Вес, кг</b>'
    if not is_cardio_mode(mode) and not editing:
        ask += _reason(reference)
    ask = _warn(note) + ask

    rest = _rest_note(db, context)
    if rest:
        ask = f'{rest}\n\n{ask}'
    await show(
        update, context, exercise_card(context, exercise, ask),
        weight_markup(exercise, reference, editing=editing),
    )
    return SET_WEIGHT


async def open_reps_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    reference = context.user_data.get('suggestion') or {}
    editing = bool(context.user_data.get('editing_set_id'))
    mode = mode_of(exercise)
    values = draft(context)

    if mode == MODE_BIKE:
        chosen = values.get('time', reference.get('time'))
        ask = '<b>Сопротивление</b>'
        if chosen is not None:
            ask = f'<b>{esc(format_clock(chosen))}</b>\n{ask}'
    elif mode == MODE_CARDIO:
        chosen = values.get('time', reference.get('time'))
        ask = '<b>Скорость, км/ч</b>'
        if chosen is not None:
            ask = f'<b>{esc(format_clock(chosen))}</b>\n{ask}'
    elif mode == MODE_BODYWEIGHT:
        ask = '<b>Повторения</b>' + ('' if editing else _reason(reference))
    else:
        chosen = values.get('weight', reference.get('weight'))
        ask = '<b>Повторения</b>'
        if chosen is not None:
            shown = to_plate(chosen, bar_of(exercise)) if bar_of(exercise) else chosen
            label = 'блин' if bar_of(exercise) else 'кг'
            ask = f'<b>{esc(fmt_num(shown))} {label}</b>\n{ask}'
    ask = _warn(note) + ask
    await show(
        update, context, exercise_card(context, exercise, ask),
        reps_markup(exercise, reference, editing=editing),
    )
    return SET_REPS


async def open_rpm_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    reference = context.user_data.get('suggestion') or {}
    values = draft(context)
    level = values.get('level', reference.get('level'))
    ask = '<b>Обороты в минуту</b>\n<i>62 или 60-65</i>'
    if level is not None:
        ask = f'<b>сопр. {esc(fmt_num(level))}</b>\n{ask}'
    ask = _warn(note) + ask
    editing = bool(context.user_data.get('editing_set_id'))
    shown = dict(reference)
    if values.get('rpm_min') is not None:
        shown['rpm_min'] = values.get('rpm_min')
        shown['rpm_max'] = values.get('rpm_max')
    await show(update, context, exercise_card(context, exercise, ask), rpm_markup(shown, editing=editing))
    return SET_RPM


async def open_distance_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    db = get_db(context)
    session_id = logging_session_id(context)
    current = db.schedule_distance(session_id, exercise.id) if session_id else None
    ask = '<b>Дистанция, км</b>\n<i>Как на тренажёре, например 4.67. Можно пропустить.</i>'
    if current:
        ask += f'\nСейчас: {current:.2f} км'
    if note:
        ask = f'⚠️ {esc(note)}\n\n{ask}'
    from handlers.ui import button
    from telegram import InlineKeyboardMarkup
    await show(
        update, context, exercise_card(context, exercise, ask),
        InlineKeyboardMarkup([[button('⏭ Пропустить', 'distskip')]]),
    )
    return SET_DISTANCE


async def open_feeling_prompt(update, context, exercise: Exercise, note: str | None = None) -> int:
    reference = context.user_data.get('suggestion') or {}
    values = draft(context)
    mode = mode_of(exercise)
    cardio = is_cardio_mode(mode)
    # Only the fields of this exercise type: stale values of another type must not leak in.
    if mode == MODE_BIKE:
        chosen = {
            'time': values.get('time', reference.get('time')),
            'level': values.get('level', reference.get('level')),
            'rpm_min': values.get('rpm_min', reference.get('rpm_min')),
            'rpm_max': values.get('rpm_max', reference.get('rpm_max')),
        }
    elif cardio:
        chosen = {
            'time': values.get('time', reference.get('time')),
            'speed': values.get('speed', reference.get('speed')),
        }
    else:
        chosen = {
            'weight': values.get('weight', reference.get('weight')),
            'repetitions': values.get('reps', reference.get('repetitions')),
        }
    chosen['units'] = reference.get('units') or ('kph' if mode == MODE_CARDIO else 'kg')
    default_feeling = reference.get('feeling') or 3
    values['feeling_default'] = default_feeling
    question = 'Сколько сил осталось?' if cardio else 'Как прошло?'
    ask = (
        f'{_warn(note)}<b>{esc(format_set(chosen, exercise))}</b>\n\n'
        f'<b>{question}</b> По умолчанию {format_feeling(default_feeling)}.'
    )
    legend_on = bool(values.get('legend'))
    if legend_on:
        ask += f'\n\n{feeling_legend_html(cardio)}'
    await show(update, context, exercise_card(context, exercise, ask), feeling_keyboard(legend_on))
    return SET_FEELING
