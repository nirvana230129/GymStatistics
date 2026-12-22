"""Choosing the date of a workout: start one for another day, or move an existing one."""

from __future__ import annotations

from datetime import date

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from dates import (
    parse_date,
    quick_days,
    relative_label,
    short_label,
    validate_workout_date,
)
from handlers.common import DATE_PICK, MENU, esc, get_db, safe_answer, show
from handlers.history import show_history_day
from handlers.prompts import show_main_menu
from handlers.ui import BACK, button, grid

START = 'start'
MOVE = 'move'


def _day_button(day: date, today: date, taken: set[date]):
    label = short_label(day)
    named = {1: 'Вчера', 2: 'Позавчера', 0: 'Сегодня'}.get((today - day).days)
    if named:
        label = f'{named} · {label}'
    if day in taken:
        label += ' 📌'
    return button(label, f'dp:{day.isoformat()}')


async def show_date_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    mode: str,
    note: str | None = None,
) -> int:
    db = get_db(context)
    today = date.today()
    context.user_data['date_mode'] = mode
    taken = set(db.get_all_dates())

    if mode == MOVE:
        session = db.get_session_by_id(context.user_data.get('date_move_session') or -1)
        if session is None:
            return await show_main_menu_after_lost(update, context)
        current = date.fromisoformat(session.date)
        days = [day for day in quick_days(today, include_today=True) if day != current]
        lines = [f'<b>📅 Новая дата</b> для тренировки <b>{esc(short_label(current))}</b>']
    else:
        days = quick_days(today)
        lines = ['<b>📅 Тренировка за другую дату</b>']
        open_session = db.get_open_session()
        if open_session:
            lines.append(
                f'⚠️ Открытая тренировка {esc(short_label(date.fromisoformat(open_session.date)))} '
                'будет закрыта.'
            )

    lines.append('Выбери день или напиши дату: <code>15.12</code> или <code>15.12.2026</code>.')
    if taken & set(days):
        lines.append('📌 — в этот день уже есть тренировка.')
    if note:
        lines.insert(0, f'⚠️ {esc(note)}\n')

    buttons = [_day_button(day, today, taken) for day in days]
    rows = [[item] for item in buttons[:2]] + grid(buttons[2:], 2)
    rows.append([button(BACK, 'dpback')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return DATE_PICK


async def show_main_menu_after_lost(update, context) -> int:
    await show_main_menu(update, context, note='Тренировка не найдена.')
    return MENU


async def _go_back(update, context) -> int:
    mode = context.user_data.get('date_mode')
    context.user_data.pop('date_mode', None)
    if mode == MOVE:
        session = get_db(context).get_session_by_id(context.user_data.get('date_move_session') or -1)
        context.user_data.pop('date_move_session', None)
        if session is not None:
            return await show_history_day(update, context, session.date)
    await show_main_menu(update, context)
    return MENU


async def _start_workout(update, context, day: date) -> int:
    db = get_db(context)
    previous = db.get_open_session()
    closed_note = ''
    if previous is not None and previous.date != day.isoformat():
        if db.set_counts(previous.id):
            closed_note = f' Тренировка {short_label(date.fromisoformat(previous.date))} закрыта.'
        else:
            db.delete_session(previous.id)  # nothing was logged: no point keeping an empty day
    session = db.open_session(day)
    context.user_data['session_id'] = session.id
    context.user_data['editing_set_id'] = None
    context.user_data.pop('date_mode', None)

    today = date.today()
    if day == today:
        note = f'Тренировка <b>{esc(short_label(day))}</b>.'
    else:
        note = (
            f'Тренировка <b>{esc(short_label(day))}</b> ({relative_label(day, today)}). '
            'Время отдыха и длительность не считаются.'
        )
    from handlers.templates import begin_workout

    return await begin_workout(update, context, note + closed_note)


async def _choose(update, context, day: date) -> int:
    db = get_db(context)
    today = date.today()
    mode = context.user_data.get('date_mode', START)

    error = validate_workout_date(day, today)
    if error:
        return await show_date_picker(update, context, mode=mode, note=error)

    if mode == MOVE:
        session_id = context.user_data.get('date_move_session')
        try:
            db.move_session_date(session_id, day)
        except ValueError as exc:
            return await show_date_picker(update, context, mode=mode, note=str(exc))
        context.user_data.pop('date_mode', None)
        context.user_data.pop('date_move_session', None)
        return await show_history_day(update, context, day.isoformat(), 'Дата изменена.')

    existing = db.get_session_by_date(day)
    open_session = db.get_open_session()
    if existing is not None and (open_session is None or open_session.id != existing.id):
        exercises = len(db.set_counts(existing.id))
        await show(
            update, context,
            f'На <b>{esc(short_label(day))}</b> уже есть тренировка ({exercises} упр.).\nДополнить её?',
            InlineKeyboardMarkup([
                [button('✅ Да, дополнить', f'dpyes:{day.isoformat()}')],
                [button('📅 Другая дата', 'dpagain')],
                [button(BACK, 'dpback')],
            ]),
        )
        return DATE_PICK
    return await _start_workout(update, context, day)


async def date_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    mode = context.user_data.get('date_mode', START)

    if data == 'dpback':
        return await _go_back(update, context)
    if data == 'dpagain':
        return await show_date_picker(update, context, mode=mode)
    if data.startswith('dpyes:'):
        return await _start_workout(update, context, date.fromisoformat(data.split(':', 1)[1]))
    if data.startswith('dp:'):
        return await _choose(update, context, date.fromisoformat(data.split(':', 1)[1]))
    return DATE_PICK


async def date_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    mode = context.user_data.get('date_mode', START)
    day = parse_date(text, date.today())
    if day is None:
        shown = text if len(text) <= 20 else text[:20] + '…'
        return await show_date_picker(
            update, context, mode=mode,
            note=f'Не понял «{shown}». Напиши дату, например 15.12 или 15.12.2026.',
        )
    return await _choose(update, context, day)
