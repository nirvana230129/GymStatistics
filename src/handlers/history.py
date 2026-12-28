"""Browsing and correcting past workouts."""

from __future__ import annotations

from datetime import date

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from dates import WEEKDAYS
from handlers.common import HISTORY, MENU, esc, get_db, safe_answer, show
from handlers.prompts import (
    current_reference,
    open_measure_prompt,
    remember_exercise,
    show_main_menu,
)
from handlers.ui import (
    BACK,
    HOME,
    build_exercise_picker,
    button,
    format_set,
    grid,
    is_cardio_mode,
    mode_of,
    set_dict,
)
from stats import (
    format_duration,
    format_exercise_summary,
    sets_label,
    summarize_session,
)
from bot_choices import fmt_num

PAGE_SIZE = 8


def _date_label(iso_day: str) -> str:
    day = date.fromisoformat(iso_day)
    return f'{iso_day} · {WEEKDAYS[day.weekday()]}'


def format_day_summary(log: list[dict]) -> str:
    """One line with the totals of a workout: exercises, sets, volume, distance, duration."""
    summary = summarize_session(log)
    if not summary['sets']:
        return ''
    parts = [f"{summary['exercises']} упр.", sets_label(summary['sets'], summary.get('stages') or 0)]
    if summary['volume']:
        parts.append(f"объём {fmt_num(round(summary['volume']))} кг")
    if summary['distance']:
        parts.append(f"{summary['distance']:.1f} км")
    if summary['minutes'] is not None:
        parts.append(f"⏱ {format_duration(summary['minutes'])}")
    return ' · '.join(parts)


async def show_history_dates(update, context, page: int = 0) -> int:
    db = get_db(context)
    dates = db.get_all_dates()[::-1]
    if not dates:
        await show_main_menu(update, context, note='Тренировок пока нет.')
        return MENU

    pages = (len(dates) + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(max(page, 0), pages - 1)
    chunk = dates[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    rows = [
        [button(_date_label(item.isoformat()), f'hd:{item.isoformat()}')]
        for item in chunk
    ]
    nav = []
    if page > 0:
        nav.append(button('◀️ Новее', f'histp:{page - 1}'))
    if page < pages - 1:
        nav.append(button('Старше ▶️', f'histp:{page + 1}'))
    if nav:
        rows.append(nav)
    rows.append([button(HOME, 'histmenu')])
    title = f'<b>📋 Тренировки</b> · {page + 1}/{pages}' if pages > 1 else '<b>📋 Тренировки</b>'
    await show(update, context, title, InlineKeyboardMarkup(rows))
    return HISTORY


async def history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'hist':
        return await show_history_dates(update, context)
    if data.startswith('histp:'):
        return await show_history_dates(update, context, int(data.split(':', 1)[1]))
    if data.startswith('savetpl:'):
        from handlers.templates import begin_save

        return await begin_save(update, context, int(data.split(':', 1)[1]), 'history')
    if data == 'histmenu':
        await show_main_menu(update, context)
        return MENU

    if data.startswith('hdate:'):
        from handlers.workout_date import MOVE, show_date_picker

        session = db.get_session_by_date(date.fromisoformat(data.split(':', 1)[1]))
        if session is None:
            return await show_history_dates(update, context)
        context.user_data['date_move_session'] = session.id
        return await show_date_picker(update, context, mode=MOVE)

    if data.startswith('hddelok:'):
        workout_date = date.fromisoformat(data.split(':', 1)[1])
        session = db.get_session_by_date(workout_date)
        db.delete_workout_by_date(workout_date)
        if session is not None and context.user_data.get('session_id') == session.id:
            context.user_data['session_id'] = None
            context.user_data['editing_set_id'] = None
        return await show_history_dates(update, context)

    if data.startswith('hddel:'):
        workout_date = data.split(':', 1)[1]
        await show(
            update, context,
            f'Удалить всю тренировку <code>{esc(workout_date)}</code> со всеми подходами?\n'
            'Это нельзя отменить.',
            InlineKeyboardMarkup([
                [button('🗑 Да, удалить', f'hddelok:{workout_date}')],
                [button(BACK, f'hd:{workout_date}')],
            ]),
        )
        return HISTORY

    if data.startswith('hdels:'):
        db.delete_set_by_id(int(data.split(':', 1)[1]))
        target = context.user_data.get('history_target')
        if target:
            return await show_history_exercise(update, context, target[0], target[1], 'Подход удалён.')
        return await show_history_dates(update, context)

    if data.startswith('hdelxok:'):
        _prefix, workout_date, exercise_id = data.split(':')
        exercise = db.get_exercise_by_id(int(exercise_id))
        if exercise is not None:
            db.delete_workout(date.fromisoformat(workout_date), exercise.name)
        return await show_history_day(update, context, workout_date, 'Упражнение убрано из дня.')

    if data.startswith('hdelx:'):
        _prefix, workout_date, exercise_id = data.split(':')
        exercise = db.get_exercise_by_id(int(exercise_id))
        label = exercise.label if exercise else 'упражнение'
        await show(
            update, context,
            f'Убрать <b>{esc(label)}</b> из дня <code>{esc(workout_date)}</code> со всеми подходами?',
            InlineKeyboardMarkup([
                [button('🗑 Да, убрать', f'hdelxok:{workout_date}:{exercise_id}')],
                [button(BACK, f'he:{workout_date}:{exercise_id}')],
            ]),
        )
        return HISTORY

    if data.startswith('hd:'):
        return await show_history_day(update, context, data.split(':', 1)[1])

    if data.startswith('hadd:'):
        _prefix, workout_date, exercise_id = data.split(':')
        return await begin_history_add(update, context, workout_date, int(exercise_id))

    if data.startswith('haddex:'):
        workout_date = data.split(':', 1)[1]
        context.user_data['history_pick'] = workout_date
        text, markup, _ids = build_exercise_picker(
            db.get_all_exercises(),
            prefix='hax',
            title='Какой тренажёр добавить в этот день?',
            footer=[[button(BACK, f'hd:{workout_date}')]],
        )
        await show(update, context, text, markup)
        return HISTORY

    if data.startswith('hax:'):
        workout_date = context.user_data.get('history_pick')
        if not workout_date:
            return await show_history_dates(update, context)
        return await begin_history_add(update, context, workout_date, int(data.split(':', 1)[1]))

    if data.startswith('he:'):
        _prefix, workout_date, exercise_id = data.split(':')
        return await show_history_exercise(update, context, workout_date, int(exercise_id))

    if data.startswith('hs:'):
        return await begin_history_edit(update, context, int(data.split(':', 1)[1]))

    return HISTORY


async def show_history_day(update, context, workout_date: str, note: str | None = None) -> int:
    db = get_db(context)
    log = db.session_log(date.fromisoformat(workout_date))
    lines = [f'<b>{esc(_date_label(workout_date))}</b>']
    if note:
        lines.extend(['', esc(note)])
    totals = format_day_summary(log)
    if totals:
        lines.append(esc(totals))
    if not log:
        lines.append('\nПусто.')
    else:
        lines.append('')
        for item in log:
            label = db.get_exercise_by_id(item['exercise_id']).label
            lines.append(f'<b>{esc(label)}</b> — {esc(format_exercise_summary(item))}')

    buttons = [
        button(db.get_exercise_by_id(item['exercise_id']).label, f"he:{workout_date}:{item['exercise_id']}")
        for item in log
    ]
    rows = grid(buttons, 1)
    if log:
        session = db.get_session_by_date(date.fromisoformat(workout_date))
        if session is not None:
            rows.append([button('💾 Как шаблон', f'savetpl:{session.id}')])
    rows.append([button('➕ Добавить упражнение', f'haddex:{workout_date}')])
    rows.append([button('📅 Изменить дату', f'hdate:{workout_date}')])
    rows.append([button('🗑 Удалить день…', f'hddel:{workout_date}')])
    rows.append([button(BACK, 'hist')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return HISTORY


async def show_history_exercise(
    update, context, workout_date: str, exercise_id: int, note: str | None = None
) -> int:
    db = get_db(context)
    log = db.session_log(date.fromisoformat(workout_date))
    item = next((entry for entry in log if entry['exercise_id'] == exercise_id), None)
    exercise = db.get_exercise_by_id(exercise_id)
    context.user_data['history_target'] = (workout_date, exercise_id)
    if item is None or exercise is None:
        return await show_history_day(update, context, workout_date, note or 'Упражнения в этот день нет.')

    lines = [f'<b>{esc(exercise.label)}</b>', esc(_date_label(workout_date))]
    if note:
        lines.extend(['', esc(note)])
    lines.append('')
    rows = []
    for index, item_set in enumerate(item['sets'], 1):
        lines.append(f'{index}. {esc(format_set(item_set, exercise))}')
        rows.append([
            button(f'✏️ Править {index}', f"hs:{item_set['id']}"),
            button(f'🗑 Удалить {index}', f"hdels:{item_set['id']}"),
        ])
    add = '➕ Добавить этап' if is_cardio_mode(mode_of(exercise)) else '➕ Добавить подход'
    rows.append([button(add, f'hadd:{workout_date}:{exercise_id}')])
    rows.append([button('🗑 Убрать упражнение из дня…', f'hdelx:{workout_date}:{exercise_id}')])
    rows.append([button(BACK, f'hd:{workout_date}')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return HISTORY


async def begin_history_add(update, context, workout_date: str, exercise_id: int) -> int:
    """Log one more set into a past day. The open workout, if any, stays untouched."""
    db = get_db(context)
    session = db.get_session_by_date(date.fromisoformat(workout_date))
    exercise = db.get_exercise_by_id(exercise_id)
    if session is None or exercise is None:
        return await show_history_dates(update, context)
    context.user_data.pop('history_pick', None)
    remember_exercise(context, exercise, None)
    context.user_data['add_to_session'] = session.id
    context.user_data['editing_set_id'] = None
    context.user_data['return_to'] = f'{workout_date}|{exercise_id}'
    context.user_data['history_target'] = (workout_date, exercise_id)
    current_reference(db, context, exercise)
    sets = context.user_data.get('today_sets') or []
    if sets:
        context.user_data['suggestion'] = {**context.user_data.get('suggestion', {}), **sets[-1]}
    return await open_measure_prompt(update, context, exercise)


async def begin_history_edit(update, context, set_id: int) -> int:
    db = get_db(context)
    row = db.get_set(set_id)
    target = context.user_data.get('history_target')
    exercise = db.get_exercise_by_id(target[1]) if target else None
    if row is None or exercise is None:
        await show(update, context, 'Подход не найден.', InlineKeyboardMarkup([[button(BACK, 'hist')]]))
        return HISTORY
    # Keep the active workout's session_id: only the set being edited belongs to the past.
    remember_exercise(context, exercise, None)
    context.user_data['editing_set_id'] = set_id
    context.user_data['return_to'] = f'{target[0]}|{target[1]}'
    context.user_data['suggestion'] = set_dict(row)
    context.user_data['today_sets'] = []
    context.user_data['previous_sets'] = []
    return await open_measure_prompt(update, context, exercise)
