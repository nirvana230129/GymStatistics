"""Browsing and correcting past workouts."""

from __future__ import annotations

from datetime import date

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from handlers.common import HISTORY, MENU, esc, get_db, safe_answer, show
from handlers.prompts import (
    open_measure_prompt,
    remember_exercise,
    show_main_menu,
)
from handlers.ui import format_set, grid, set_dict

PAGE_SIZE = 8
WEEKDAYS = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')


def _date_label(iso_day: str) -> str:
    day = date.fromisoformat(iso_day)
    return f'{iso_day} · {WEEKDAYS[day.weekday()]}'


async def show_history_dates(update, context, page: int = 0) -> int:
    db = get_db(context)
    dates = db.get_all_dates()[::-1]
    if not dates:
        await show_main_menu(update, context, note='Записей пока нет.')
        return MENU

    pages = (len(dates) + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(max(page, 0), pages - 1)
    chunk = dates[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    rows = [
        [InlineKeyboardButton(_date_label(item.isoformat()), callback_data=f'hd:{item.isoformat()}')]
        for item in chunk
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton('◀️ Новее', callback_data=f'histp:{page - 1}'))
    if page < pages - 1:
        nav.append(InlineKeyboardButton('Старше ▶️', callback_data=f'histp:{page + 1}'))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton('В меню', callback_data='histmenu')])
    title = f'<b>Записи</b> · {page + 1}/{pages}' if pages > 1 else '<b>Записи</b>'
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
    if data == 'histmenu':
        await show_main_menu(update, context)
        return MENU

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
            f'Удалить всю тренировку <code>{esc(workout_date)}</code>?',
            InlineKeyboardMarkup([
                [InlineKeyboardButton('Да, удалить', callback_data=f'hddelok:{workout_date}')],
                [InlineKeyboardButton('Назад', callback_data=f'hd:{workout_date}')],
            ]),
        )
        return HISTORY

    if data.startswith('hdels:'):
        db.delete_set_by_id(int(data.split(':', 1)[1]))
        target = context.user_data.get('history_target')
        if target:
            return await show_history_exercise(update, context, target[0], target[1], 'Подход удалён')
        return await show_history_dates(update, context)

    if data.startswith('hdelxok:'):
        _prefix, workout_date, exercise_id = data.split(':')
        exercise = db.get_exercise_by_id(int(exercise_id))
        if exercise is not None:
            db.delete_workout(date.fromisoformat(workout_date), exercise.name)
        return await show_history_day(update, context, workout_date, 'Упражнение убрано из дня')

    if data.startswith('hdelx:'):
        _prefix, workout_date, exercise_id = data.split(':')
        exercise = db.get_exercise_by_id(int(exercise_id))
        label = exercise.label if exercise else 'упражнение'
        await show(
            update, context,
            f'Убрать <b>{esc(label)}</b> из дня <code>{esc(workout_date)}</code> со всеми подходами?',
            InlineKeyboardMarkup([
                [InlineKeyboardButton('Да, убрать', callback_data=f'hdelxok:{workout_date}:{exercise_id}')],
                [InlineKeyboardButton('Назад', callback_data=f'he:{workout_date}:{exercise_id}')],
            ]),
        )
        return HISTORY

    if data.startswith('hd:'):
        return await show_history_day(update, context, data.split(':', 1)[1])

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
    if not log:
        lines.append('\nПусто.')
    buttons = [
        InlineKeyboardButton(
            f"{item['alias'] or item['name']} · {len(item['sets'])}",
            callback_data=f"he:{workout_date}:{item['exercise_id']}",
        )
        for item in log
    ]
    rows = grid(buttons, 1)
    rows.append([InlineKeyboardButton('Удалить день', callback_data=f'hddel:{workout_date}')])
    rows.append([InlineKeyboardButton('К датам', callback_data='hist')])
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
        return await show_history_day(update, context, workout_date, note or 'Упражнения в этот день нет')

    lines = [f'<b>{esc(exercise.label)}</b>', esc(workout_date)]
    if note:
        lines.extend(['', esc(note)])
    rows = []
    for index, item_set in enumerate(item['sets'], 1):
        lines.append(f'{index}. {esc(format_set(item_set))}')
        rows.append([
            InlineKeyboardButton(f'Править {index}', callback_data=f"hs:{item_set['id']}"),
            InlineKeyboardButton(f'Удалить {index}', callback_data=f"hdels:{item_set['id']}"),
        ])
    rows.append([InlineKeyboardButton(
        'Убрать упражнение из дня',
        callback_data=f'hdelx:{workout_date}:{exercise_id}',
    )])
    rows.append([InlineKeyboardButton('К дню', callback_data=f'hd:{workout_date}')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return HISTORY


async def begin_history_edit(update, context, set_id: int) -> int:
    db = get_db(context)
    row = db.get_set(set_id)
    target = context.user_data.get('history_target')
    exercise = db.get_exercise_by_id(target[1]) if target else None
    if row is None or exercise is None:
        await show(update, context, 'Подход не найден.')
        return HISTORY
    # Keep the active workout's session_id: only the set being edited belongs to the past.
    remember_exercise(context, exercise, None)
    context.user_data['editing_set_id'] = set_id
    context.user_data['return_to'] = f'{target[0]}|{target[1]}'
    context.user_data['suggestion'] = set_dict(row)
    context.user_data['today_sets'] = []
    context.user_data['previous_last'] = None
    return await open_measure_prompt(update, context, exercise)
