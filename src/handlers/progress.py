"""Progress screens: a chart and the latest numbers for one exercise."""

from __future__ import annotations

import asyncio
import io

from telegram import InlineKeyboardMarkup, InputMediaPhoto, Update
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes

from charts import render_cardio_chart, render_cardio_profile, render_strength_chart
from database.models import Exercise
from handlers.common import HTML, MENU, PROGRESS, get_db, safe_answer, show
from handlers.prompts import show_main_menu
from handlers.ui import HOME, build_exercise_picker, button
from stats import (
    MODE_ASSISTED,
    MODE_BIKE,
    MODE_CARDIO,
    body_lookup,
    exercise_mode,
    format_progress,
    summarize_days,
)

LAST_N = 10
VIEW_MAIN = 'main'
VIEW_PROFILE = 'profile'


async def show_progress_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    note: str | None = None,
    *,
    fresh: bool = False,
) -> int:
    db = get_db(context)
    text, markup, _ids = build_exercise_picker(
        db.get_all_exercises(),
        prefix='pg',
        title='📈 Прогресс: выбери тренажёр',
        footer=[[button(HOME, 'pgmenu')]],
    )
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, markup, fresh=fresh)
    return PROGRESS


def _controls(exercise: Exercise, view: str, limit: str, sessions: int) -> InlineKeyboardMarkup | None:
    """Buttons under the chart: how many sessions to show and (cardio) which chart."""
    rows = []
    mode = exercise_mode(exercise.type, exercise.weight_type, exercise.cardio_kind)
    cardio = mode in (MODE_CARDIO, MODE_BIKE)
    if sessions > LAST_N and view == VIEW_MAIN:
        rows.append([
            button(f"{'• ' if limit == str(LAST_N) else ''}Последние {LAST_N}", f'pgr:{exercise.id}:{view}:{LAST_N}'),
            button(f"{'• ' if limit == 'all' else ''}Всё", f'pgr:{exercise.id}:{view}:all'),
        ])
    if cardio:
        rows.append([
            button(f"{'• ' if view == VIEW_MAIN else ''}📊 Динамика", f'pgr:{exercise.id}:{VIEW_MAIN}:{limit}'),
            button(f"{'• ' if view == VIEW_PROFILE else ''}⏱ Профиль", f'pgr:{exercise.id}:{VIEW_PROFILE}:{limit}'),
        ])
    return InlineKeyboardMarkup(rows) if rows else None


async def render_progress(
    db, exercise: Exercise, *, view: str = VIEW_MAIN, limit: str | None = None
) -> tuple[bytes | None, str, InlineKeyboardMarkup | None]:
    """PNG (``None`` when there is too little data), HTML caption and chart controls."""
    mode = exercise_mode(exercise.type, exercise.weight_type, exercise.cardio_kind)
    body_of = body_lookup(db.body_weights()) if mode == MODE_ASSISTED else None
    distance_of = db.exercise_distances(exercise.id).get if mode == MODE_BIKE else None
    stats = summarize_days(
        db.exercise_history(exercise.id), mode=mode, body_of=body_of, distance_of=distance_of
    )
    caption = format_progress(exercise.label, stats, mode=mode)
    cardio = mode in (MODE_CARDIO, MODE_BIKE)
    bike = mode == MODE_BIKE

    if limit is None:
        limit = str(LAST_N) if len(stats) > LAST_N else 'all'
    if cardio and len(stats) == 1:
        view = VIEW_PROFILE

    if view == VIEW_PROFILE and cardio and stats:
        previous = stats[-2] if len(stats) > 1 else None
        png = await asyncio.to_thread(
            render_cardio_profile, exercise.label, stats[-1], previous, bike=bike
        )
    elif len(stats) >= 2:
        shown = stats[-LAST_N:] if limit == str(LAST_N) else stats
        if cardio:
            png = await asyncio.to_thread(render_cardio_chart, exercise.label, shown, bike=bike)
        else:
            png = await asyncio.to_thread(render_strength_chart, exercise.label, shown, mode=mode)
    else:
        if stats:
            caption += '\n\nДля графика нужно хотя бы две тренировки.'
        return None, caption, None
    return png, caption, _controls(exercise, view, limit, len(stats))


async def send_exercise_progress(update: Update, context: ContextTypes.DEFAULT_TYPE, exercise: Exercise) -> bool:
    """Send chart + caption as a new message. Returns True when a chart was sent."""
    chat_id = update.effective_chat.id
    try:
        png, caption, markup = await render_progress(get_db(context), exercise)
        if png is None:
            await context.bot.send_message(chat_id=chat_id, text=caption, parse_mode=HTML)
            return False
        await context.bot.send_photo(
            chat_id=chat_id, photo=io.BytesIO(png), caption=caption, parse_mode=HTML,
            reply_markup=markup,
        )
        return True
    except (BadRequest, NetworkError, TimedOut):
        await context.bot.send_message(chat_id=chat_id, text='Не удалось отправить график, попробуй ещё раз.')
        return False


async def range_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Chart buttons (``pgr:<id>:<view>:<limit>``): redraw the same message. Works in any state."""
    query = update.callback_query
    await safe_answer(query)
    _prefix, exercise_id, view, limit = query.data.split(':')
    exercise = get_db(context).get_exercise_by_id(int(exercise_id))
    if exercise is None:
        return
    try:
        png, caption, markup = await render_progress(get_db(context), exercise, view=view, limit=limit)
        if png is None:
            return
        await query.edit_message_media(
            media=InputMediaPhoto(io.BytesIO(png), caption=caption, parse_mode=HTML),
            reply_markup=markup,
        )
    except BadRequest as error:
        if 'not modified' not in str(error).lower():
            await safe_answer(query, 'Не удалось обновить график.')
    except (NetworkError, TimedOut):
        await safe_answer(query, 'Не удалось обновить график.')


async def progress_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data

    if data == 'pgmenu':
        await show_main_menu(update, context)
        return MENU

    exercise = get_db(context).get_exercise_by_id(int(data.split(':', 1)[1]))
    if exercise is None:
        return await show_progress_picker(update, context, note='Тренажёр не найден.')
    await send_exercise_progress(update, context, exercise)
    return await show_progress_picker(update, context, fresh=True)
