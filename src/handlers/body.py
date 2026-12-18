"""Body weight (asked before a workout, entered from the menu) and the statistics screen."""

from __future__ import annotations

import asyncio
import io
from datetime import date

from telegram import InlineKeyboardMarkup, Update
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes

from bot_choices import fmt_num, parse_number
from charts import render_overview
from dates import relative_label, short_label
from handlers.common import BODY_WEIGHT, HTML, MENU, esc, get_db, safe_answer, show
from handlers.prompts import show_exercise_picker, show_main_menu
from handlers.ui import BACK, button
from stats import attendance_summary, format_attendance, format_body_weight

ASK_EVERY_DAYS = 7
MIN_KG, MAX_KG = 25.0, 400.0
START, MENU_ORIGIN = 'start', 'menu'

NOT_A_WEIGHT = f'Нужно число от {fmt_num(MIN_KG)} до {fmt_num(MAX_KG)}, например 82.5.'


def should_ask(db, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Before a workout, when the last measurement is a week old (and not skipped today)."""
    today = date.today()
    if context.user_data.get('bw_skip_day') == today.isoformat():
        return False
    last = db.last_body_weight()
    return last is None or (today - last[0]).days >= ASK_EVERY_DAYS


def _markup(last: tuple[date, float] | None, origin: str) -> InlineKeyboardMarkup:
    rows = []
    if last is not None:
        kg = last[1]
        rows.append([button(f'✅ {fmt_num(kg)} — как в прошлый раз', f'bw:{fmt_num(kg)}')])
        rows.append([
            button(fmt_num(round(kg + offset, 1)), f'bw:{fmt_num(round(kg + offset, 1))}')
            for offset in (-1, -0.5, 0.5, 1)
        ])
    if origin == START:
        rows.append([button('⏭ Пропустить', 'bwskip')])
    else:
        rows.append([button(BACK, 'bwback')])
    return InlineKeyboardMarkup(rows)


async def begin_body_weight(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, origin: str, note: str | None = None
) -> int:
    db = get_db(context)
    context.user_data['bw_origin'] = origin
    last = db.last_body_weight()
    lines = ['⚖️ <b>Вес тела, кг</b>']
    if last is not None:
        lines.append(
            f'Последний замер: <b>{esc(fmt_num(last[1]))} кг</b> · '
            f'{esc(short_label(last[0]))} ({relative_label(last[0], date.today())})'
        )
    lines.append('<i>Нужен для нагрузки в подтягиваниях с помощью и для статистики.</i>')
    text = '\n'.join(lines)
    if note:
        text = f'⚠️ {esc(note)}\n\n{text}'
    await show(update, context, text, _markup(last, origin))
    return BODY_WEIGHT


async def _continue(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> int:
    origin = context.user_data.pop('bw_origin', MENU_ORIGIN)
    if origin == START:
        return await show_exercise_picker(update, context, get_db(context), note=note)
    await show_main_menu(update, context, note=note)
    return MENU


def _save(context: ContextTypes.DEFAULT_TYPE, kg: float) -> str:
    get_db(context).set_body_weight(date.today(), kg)
    return f'⚖️ Вес тела {fmt_num(kg)} кг записан.'


async def body_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    if data == 'bwskip':
        context.user_data['bw_skip_day'] = date.today().isoformat()
        return await _continue(update, context)
    if data == 'bwback':
        return await _continue(update, context)
    kg = parse_number(data.split(':', 1)[1])
    if kg is None or not MIN_KG <= kg <= MAX_KG:
        return await begin_body_weight(
            update, context, origin=context.user_data.get('bw_origin', MENU_ORIGIN), note=NOT_A_WEIGHT
        )
    return await _continue(update, context, note=_save(context, kg))


async def body_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    kg = parse_number(update.message.text)
    if kg is None or not MIN_KG <= kg <= MAX_KG:
        return await begin_body_weight(
            update, context, origin=context.user_data.get('bw_origin', MENU_ORIGIN), note=NOT_A_WEIGHT
        )
    return await _continue(update, context, note=_save(context, kg))


# --- statistics screen ---

def overview_caption(db) -> str:
    today = date.today()
    parts = [
        '<b>📊 Статистика</b>',
        format_attendance(attendance_summary(db.workout_days(), today), today),
    ]
    body = format_body_weight(db.body_weights(), today)
    if body:
        parts.append(body)
    return '\n\n'.join(parts)


async def send_overview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """The chart as a new message, then the menu below it."""
    db = get_db(context)
    today = date.today()
    caption = overview_caption(db)
    chat_id = update.effective_chat.id
    summary = attendance_summary(db.workout_days(), today)
    try:
        if summary['total']:
            png = await asyncio.to_thread(render_overview, summary['weekly'], db.body_weights())
            await context.bot.send_photo(
                chat_id=chat_id, photo=io.BytesIO(png), caption=caption, parse_mode=HTML
            )
        else:
            await context.bot.send_message(chat_id=chat_id, text=caption, parse_mode=HTML)
    except (BadRequest, NetworkError, TimedOut):
        await context.bot.send_message(chat_id=chat_id, text='Не удалось отправить статистику, попробуй ещё раз.')
    await show_main_menu(update, context, fresh=True)
    return MENU
