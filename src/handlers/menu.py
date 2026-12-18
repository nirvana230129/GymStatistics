"""Main menu, finishing a workout and the /export command."""

from __future__ import annotations

import io
import json
from datetime import date

from telegram import InputFile, Update
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes

from backup import export_json, safe_snapshot
from handlers.common import (
    MENU,
    backup_dir,
    clear_transient,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers import body
from handlers.machines import show_machines
from handlers.progress import show_progress_picker
from handlers.prompts import show_exercise_picker, show_main_menu
from handlers.ui import main_keyboard
from handlers.workout_date import show_date_picker
from stats import format_session_summary, summarize_session


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    clear_transient(context)
    await show_main_menu(update, context)
    return MENU


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Drop whatever is half-entered and go back to the menu."""
    clear_transient(context)
    await show_main_menu(update, context, note='Отменено.')
    return MENU


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data in ('start_session', 'resume'):
        session = db.get_open_session() if data == 'resume' else None
        session = session or db.open_session(date.today())
        context.user_data['session_id'] = session.id
        context.user_data['editing_set_id'] = None
        if body.should_ask(db, context):
            return await body.begin_body_weight(update, context, origin=body.START)
        return await show_exercise_picker(update, context, db)
    if data == 'finish':
        return await finish_session(update, context)
    if data == 'pick_date':
        return await show_date_picker(update, context, mode='start')
    if data == 'machines':
        return await show_machines(update, context)
    if data == 'progress':
        return await show_progress_picker(update, context)
    if data == 'overview':
        return await body.send_overview(update, context)
    if data == 'bodyweight':
        return await body.begin_body_weight(update, context, origin=body.MENU_ORIGIN)
    return MENU


async def finish_session(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db = get_db(context)
    session_id = context.user_data.get('session_id')
    session = db.get_session_by_id(session_id) if session_id else None
    session = session or db.get_open_session()

    if session is None:
        text = 'Нет открытой тренировки.'
    else:
        summary = summarize_session(db.session_log(date.fromisoformat(session.date)))
        if summary['sets'] == 0:
            db.delete_session(session.id)
            text = 'Пустая тренировка не сохранена.'
        else:
            db.close_session(session.id)
            safe_snapshot(db, backup_dir())
            text = (
                f'Тренировка <code>{esc(session.date)}</code> закрыта.\n'
                f'{esc(format_session_summary(summary))}'
            )

    context.user_data['session_id'] = None
    clear_transient(context)
    await show(update, context, text, main_keyboard(False))
    return MENU


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send the whole history as a JSON file."""
    payload = json.dumps(export_json(get_db(context)), ensure_ascii=False, indent=1).encode('utf-8')
    await update.message.reply_document(
        document=InputFile(io.BytesIO(payload), filename=f'gym_export_{date.today().isoformat()}.json'),
        caption='Полная история тренировок.',
    )


async def stale_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Button from a conversation that no longer exists (e.g. very old message)."""
    await safe_answer(update.callback_query, 'Кнопка устарела. Нажми /start.', show_alert=True)


async def stray_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Text nobody asked for: tidy it away mid-wizard, hint at /start otherwise."""
    if context.user_data.get('prompt'):
        try:
            await update.message.delete()
            return
        except (BadRequest, NetworkError, TimedOut):
            pass
    await update.message.reply_text('Нажми /start, чтобы открыть меню.')
