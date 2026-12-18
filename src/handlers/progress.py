"""Progress screens: a chart and the latest numbers for one exercise."""

from __future__ import annotations

import asyncio
import io

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes

from charts import render_progress_chart
from database.models import Exercise
from database.tables.exercises import ASSISTED, CARDIO
from handlers.common import HTML, MENU, PROGRESS, get_db, safe_answer, show
from handlers.prompts import show_main_menu
from handlers.ui import build_exercise_picker
from stats import format_progress, summarize_days


async def show_progress_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    note: str | None = None,
    *,
    fresh: bool = False,
) -> int:
    db = get_db(context)
    text, markup, _ids = build_exercise_picker(
        db.get_all_exercises(), prefix='pg', service=False, title='Прогресс: выбери тренажёр'
    )
    if note:
        text = f'{note}\n\n{text}'
    keyboard = list(markup.inline_keyboard) + [[InlineKeyboardButton('В меню', callback_data='pgmenu')]]
    await show(update, context, text, InlineKeyboardMarkup(keyboard), fresh=fresh)
    return PROGRESS


async def send_exercise_progress(update: Update, context: ContextTypes.DEFAULT_TYPE, exercise: Exercise) -> bool:
    """Send chart + caption as a new message. Returns True when a chart was sent."""
    db = get_db(context)
    cardio = exercise.type == CARDIO
    assisted = exercise.weight_type == ASSISTED
    stats = summarize_days(db.exercise_history(exercise.id), cardio=cardio, assisted=assisted)
    caption = format_progress(exercise.label, stats, cardio=cardio, assisted=assisted)
    chat_id = update.effective_chat.id

    try:
        if len(stats) >= 2:
            png = await asyncio.to_thread(
                render_progress_chart,
                exercise.label,
                stats,
                ylabel='км/ч' if cardio else ('кг (меньше — лучше)' if assisted else 'кг'),
                invert=assisted,
            )
            await context.bot.send_photo(
                chat_id=chat_id, photo=io.BytesIO(png), caption=caption, parse_mode=HTML
            )
            return True
        if stats:
            caption += '\n\nДля графика нужно хотя бы две тренировки.'
        await context.bot.send_message(chat_id=chat_id, text=caption, parse_mode=HTML)
    except (BadRequest, NetworkError, TimedOut):
        await context.bot.send_message(chat_id=chat_id, text='Не удалось отправить график, попробуй ещё раз.')
    return False


async def progress_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data

    if data == 'pgmenu':
        await show_main_menu(update, context)
        return MENU

    exercise = get_db(context).get_exercise_by_id(int(data.split(':', 1)[1]))
    if exercise is None:
        return await show_progress_picker(update, context, note='Упражнение не найдено.')
    await send_exercise_progress(update, context, exercise)
    return await show_progress_picker(update, context, fresh=True)
