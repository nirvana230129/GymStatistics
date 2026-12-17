"""
Telegram bot for logging gym sets between approaches.

The logging wizard edits one message and removes the number the user just sent,
so the chat does not grow on every step.
"""

from __future__ import annotations

import logging
import os
from datetime import date
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from bot_choices import (
    feeling_button_label,
    feeling_legend_html,
    format_feeling,
    fmt_num,
    humanize_error,
    reference_metrics,
    rep_options,
    setting_value_options,
    speed_options,
    time_options,
    validate_cardio,
    validate_strength,
    weight_options,
)
from database.database import Database
from database.tables.exercises import CARDIO, NORMAL, STRENGTH
from machine_settings import dump_settings, format_settings, parse_settings

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

(
    MENU,
    CHOOSE_EXERCISE,
    SET_WEIGHT,
    SET_REPS,
    SET_FEELING,
    SETTINGS,
    SETTING_NAME,
    SETTING_VALUE,
    HISTORY,
    NEW_NAME,
    NEW_ALIAS,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    NEW_STEP,
    NEW_SETTINGS,
) = range(15)

ACCEPT_DEFAULT = frozenset({'', 'ok', 'да', '+'})
HTML = ParseMode.HTML


def _allowed_user_ids() -> set[int]:
    raw = os.environ.get('TELEGRAM_ALLOWED_USER_ID', '')
    return {int(part) for part in raw.split(',') if part.strip()}


def _db_path() -> str:
    return os.environ.get(
        'GYM_DB_PATH',
        str(Path(__file__).resolve().parent / 'database' / 'gym_tracker.db'),
    )


def get_db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    if 'db' not in context.application.bot_data:
        context.application.bot_data['db'] = Database(_db_path())
    return context.application.bot_data['db']


def esc(value) -> str:
    import html
    return html.escape(str(value))


def exercise_label(row: tuple) -> str:
    return row[2] or row[1]


def set_tuple_to_dict(row: tuple) -> dict:
    return {
        'id': row[0],
        'feeling': row[2],
        'position': row[3],
        'weight': row[4],
        'repetitions': row[5],
        'time': row[6],
        'speed': row[7],
        'units': row[8],
    }


def format_set(row_or_dict) -> str:
    if isinstance(row_or_dict, dict):
        data = row_or_dict
    else:
        data = set_tuple_to_dict(row_or_dict)
    units = data.get('units') or ''
    feeling = data.get('feeling')
    if data.get('weight') is not None:
        reps = data.get('repetitions')
        reps_text = reps if reps is not None else '—'
        text = f"{fmt_num(data['weight'])} {units} × {reps_text}"
    else:
        text = f"{data.get('time')}с @ {fmt_num(data['speed']) if data.get('speed') is not None else '?'} {units}"
    if feeling is not None:
        text += f', {format_feeling(feeling)}'
    return text


def option_rows(values, prefix: str) -> list[list[InlineKeyboardButton]]:
    buttons = [
        InlineKeyboardButton(fmt_num(value), callback_data=f'{prefix}:{fmt_num(value)}')
        for value in values
    ]
    if not buttons:
        return []
    if len(buttons) <= 3:
        return [buttons]
    return [buttons[:3], buttons[3:]]


def grid(buttons: list[InlineKeyboardButton], width: int = 2) -> list[list[InlineKeyboardButton]]:
    return [buttons[index:index + width] for index in range(0, len(buttons), width)]


async def safe_answer(query, text: str | None = None, *, show_alert: bool = False) -> None:
    """Acknowledge a button press without aborting the conversation on network blips."""
    if query is None:
        return
    try:
        await query.answer(text=text, show_alert=show_alert)
    except (BadRequest, NetworkError, TimedOut) as error:
        logger.info('Callback answer skipped: %s', error)


async def _call_with_retry(action, *, attempts: int = 2):
    last_error = None
    for attempt in range(attempts):
        try:
            return await action()
        except (NetworkError, TimedOut) as error:
            last_error = error
            logger.info('Telegram call failed (attempt %s/%s): %s', attempt + 1, attempts, error)
        except BadRequest as error:
            if 'not modified' in str(error).lower():
                return None
            raise
    if last_error is not None:
        logger.warning('Telegram call gave up: %s', last_error)
    return None


async def show(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, markup=None) -> None:
    """Edit the current wizard message. Drop the user's number so the chat stays put."""
    query = update.callback_query
    if query is not None and query.message is not None:
        await _call_with_retry(
            lambda: query.edit_message_text(text, reply_markup=markup, parse_mode=HTML)
        )
        context.user_data['prompt'] = (query.message.chat_id, query.message.message_id)
        return

    message = update.message
    if message is not None:
        try:
            await message.delete()
        except (BadRequest, NetworkError, TimedOut):
            pass

    stored = context.user_data.get('prompt')
    if stored:
        try:
            await context.bot.edit_message_text(
                text,
                chat_id=stored[0],
                message_id=stored[1],
                reply_markup=markup,
                parse_mode=HTML,
            )
            return
        except BadRequest as error:
            if 'not modified' in str(error).lower():
                return
            logger.info('Prompt edit failed, sending a new message: %s', error)
        except (NetworkError, TimedOut) as error:
            logger.info('Prompt edit network error, retrying once: %s', error)
            edited = await _call_with_retry(
                lambda: context.bot.edit_message_text(
                    text,
                    chat_id=stored[0],
                    message_id=stored[1],
                    reply_markup=markup,
                    parse_mode=HTML,
                ),
                attempts=1,
            )
            if edited is not None:
                return

    sent = await _call_with_retry(
        lambda: context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text,
            reply_markup=markup,
            parse_mode=HTML,
        )
    )
    if sent is not None:
        context.user_data['prompt'] = (sent.chat_id, sent.message_id)


async def ensure_authorized(update: Update) -> bool:
    allowed = _allowed_user_ids()
    user = update.effective_user
    if not allowed or user is None or user.id not in allowed:
        if update.callback_query:
            await safe_answer(update.callback_query, 'Доступ запрещён.', show_alert=True)
        elif update.message:
            await update.message.reply_text('Доступ запрещён.')
        return False
    return True


def main_keyboard(has_open: bool) -> InlineKeyboardMarkup:
    rows = []
    if has_open:
        rows.append([InlineKeyboardButton('▶️ Продолжить', callback_data='resume')])
    else:
        rows.append([InlineKeyboardButton('▶️ Начать тренировку', callback_data='start_session')])
    rows.append([InlineKeyboardButton('📋 Записи', callback_data='hist')])
    rows.append([InlineKeyboardButton('➕ Новый тренажёр', callback_data='new_exercise')])
    if has_open:
        rows.append([InlineKeyboardButton('⏹ Закончить', callback_data='finish')])
    return InlineKeyboardMarkup(rows)


def build_exercise_picker(exercises: list[tuple]) -> tuple[str, InlineKeyboardMarkup, list[int]]:
    """
    Left-aligned grouped list in the message body, numbered buttons below.

    Returns prompt text, keyboard and exercise ids in the same order as the numbers.
    """
    rows = list(exercises)
    rows.sort(key=lambda row: ((row[3] or '\uffff').casefold(), exercise_label(row).casefold()))

    lines = ['<b>Выбери тренажёр</b>']
    buttons: list[InlineKeyboardButton] = []
    ordered_ids: list[int] = []
    current_group = object()

    for index, row in enumerate(rows, 1):
        group = row[3] or 'Без группы'
        if group != current_group:
            current_group = group
            lines.extend(['', f'<b>{esc(group)}</b>'])
        lines.append(f'{index}. {esc(exercise_label(row))}')
        ordered_ids.append(row[0])
        buttons.append(InlineKeyboardButton(str(index), callback_data=f'ex:{row[0]}'))

    if not rows:
        lines.append('\nПока пусто. Добавь тренажёр.')

    keyboard = grid(buttons, 5)
    keyboard.append([InlineKeyboardButton('➕ Новый тренажёр', callback_data='new_exercise')])
    keyboard.append([InlineKeyboardButton('⏹ Закончить', callback_data='finish')])
    return '\n'.join(lines), InlineKeyboardMarkup(keyboard), ordered_ids


def exercises_picker(db: Database) -> tuple[str, InlineKeyboardMarkup]:
    text, markup, _ids = build_exercise_picker(db.get_all_exercises())
    return text, markup


async def show_exercise_picker(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    note: str | None = None,
) -> None:
    text, markup = exercises_picker(db)
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, markup)


def after_set_keyboard(can_repeat: bool) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton('Ещё подход', callback_data='another_set')]]
    if can_repeat:
        rows.append([InlineKeyboardButton('Такой же', callback_data='same')])
    rows.append([
        InlineKeyboardButton('Удалить последний', callback_data='dellast'),
        InlineKeyboardButton('Исправить', callback_data='fix_last'),
    ])
    rows.append([InlineKeyboardButton('📋 Другой тренажёр', callback_data='next_exercise')])
    rows.append([
        InlineKeyboardButton('⚙️ Настройки', callback_data='settings'),
        InlineKeyboardButton('⏹ Закончить', callback_data='finish'),
    ])
    return InlineKeyboardMarkup(rows)


def feeling_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(feeling_button_label(number), callback_data=f'feel:{number}')
        for number in range(1, 6)
    ], [InlineKeyboardButton('Назад', callback_data='back_reps')]])


def current_reference(db: Database, context: ContextTypes.DEFAULT_TYPE, weight_override=None) -> dict:
    exercise_name = context.user_data['exercise_name']
    session_id = context.user_data.get('session_id')
    current_rows = db.get_sets_for_exercise(exercise_name, session_id=session_id)
    current_last = set_tuple_to_dict(current_rows[-1]) if current_rows else None
    suggestion = db.get_suggestion(exercise_name, session_id=session_id) or {}
    previous = db.get_previous_sets(exercise_name, before_session_id=session_id)
    previous_last = previous[-1] if previous else None
    draft = reference_metrics(current_last, suggestion, previous_last, weight_override)
    context.user_data['suggestion'] = draft
    context.user_data['today_sets'] = [set_tuple_to_dict(row) for row in current_rows]
    context.user_data['previous_last'] = previous_last
    return draft


def exercise_card(context: ContextTypes.DEFAULT_TYPE, exercise: tuple, ask: str) -> str:
    label = esc(exercise_label(exercise))
    lines = [f'<b>{label}</b>']
    if exercise[2] and exercise[2] != exercise[1]:
        lines.append(f'<code>{esc(exercise[1])}</code>')

    settings = format_settings(exercise[6])
    if settings:
        lines.extend(['', '<b>Настройки</b>', esc(settings)])

    today = context.user_data.get('today_sets') or []
    if today:
        lines.extend(['', '<b>Сегодня</b>'])
        for index, item in enumerate(today, 1):
            lines.append(f'{index}. {esc(format_set(item))}')
    previous = context.user_data.get('previous_last')
    if previous:
        lines.extend(['', f'<b>Прошлый раз:</b> {esc(format_set(previous))}'])

    lines.extend(['', ask])
    return '\n'.join(lines)


def weight_markup(draft: dict, is_strength: bool) -> InlineKeyboardMarkup:
    if is_strength:
        rows = option_rows(weight_options(draft.get('weight')), 'w')
    else:
        rows = option_rows(time_options(draft.get('time')), 't')
    rows.append([InlineKeyboardButton('Настройки', callback_data='settings')])
    rows.append([InlineKeyboardButton('Назад', callback_data='back_after')])
    return InlineKeyboardMarkup(rows)


def reps_markup(draft: dict, is_strength: bool) -> InlineKeyboardMarkup:
    if is_strength:
        rows = option_rows(rep_options(draft.get('repetitions')), 'r')
    else:
        rows = option_rows(speed_options(draft.get('speed')), 's')
    rows.append([InlineKeyboardButton('Назад', callback_data='back_weight')])
    return InlineKeyboardMarkup(rows)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    db = get_db(context)
    open_session = db.get_open_session()
    text = (
        '<b>GymStatistics</b>\n'
        'После подхода спросит <b>как прошло</b> (1–5):\n'
        f'{feeling_legend_html()}'
    )
    if open_session:
        text += f'\n\nОткрыта тренировка <code>{esc(open_session[1])}</code>.'
    await show(update, context, text, main_keyboard(open_session is not None))
    return MENU


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'start_session':
        session = db.open_session()
        context.user_data['session_id'] = session[0]
        context.user_data['editing_set_id'] = None
        await show_exercise_picker(
            update, context, db,
            note=f'Тренировка <code>{esc(session[1])}</code>.',
        )
        return CHOOSE_EXERCISE

    if data == 'resume':
        session = db.get_open_session() or db.open_session()
        context.user_data['session_id'] = session[0]
        context.user_data['editing_set_id'] = None
        await show_exercise_picker(
            update, context, db,
            note=f'Продолжаем <code>{esc(session[1])}</code>.',
        )
        return CHOOSE_EXERCISE

    if data == 'finish':
        return await finish_session(update, context)

    if data == 'new_exercise':
        context.user_data['new_exercise'] = {}
        await show(update, context, '<b>Название</b> тренажёра:')
        return NEW_NAME

    if data == 'hist' or data.startswith('hd'):
        return await history_callback(update, context)

    return MENU


async def finish_session(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db = get_db(context)
    try:
        closed = db.close_session(context.user_data.get('session_id'))
        text = f'Тренировка <code>{esc(closed[1])}</code> закрыта.'
    except ValueError:
        text = 'Нет открытой тренировки.'
    context.user_data['session_id'] = None
    context.user_data['editing_set_id'] = None
    await show(update, context, text, main_keyboard(False))
    return MENU


def remember_exercise(context, exercise: tuple, session_id: int | None) -> None:
    context.user_data['exercise_id'] = exercise[0]
    context.user_data['exercise_name'] = exercise[1]
    context.user_data['exercise_type'] = exercise[4]
    context.user_data['weight_type'] = exercise[5]
    context.user_data['weight_step'] = exercise[7]
    if session_id is not None:
        context.user_data['session_id'] = session_id


async def open_measure_prompt(update, context, exercise: tuple) -> int:
    db = get_db(context)
    if context.user_data.get('editing_set_id'):
        draft = context.user_data.get('suggestion') or {}
    else:
        draft = current_reference(db, context)
    is_strength = exercise[4] == STRENGTH
    if is_strength:
        ask = '<b>Вес, кг.</b> Кнопка или число.'
        if draft.get('weight') is not None:
            ask += f' Середина — {esc(fmt_num(draft["weight"]))}'
    else:
        ask = '<b>Время, сек.</b> Кнопка или число.'
    await show(update, context, exercise_card(context, exercise, ask), weight_markup(draft, is_strength))
    return SET_WEIGHT


async def open_reps_prompt(update, context, exercise: tuple, note: str | None = None) -> int:
    draft = context.user_data.get('suggestion') or {}
    is_strength = exercise[4] == STRENGTH
    if is_strength:
        chosen = context.user_data.get('draft_weight', draft.get('weight'))
        ask = '<b>Повторения.</b> Кнопка или число.'
        if chosen is not None:
            ask = f'<b>{esc(fmt_num(chosen))} кг</b>\n{ask}'
        if draft.get('repetitions') is not None:
            ask += f' Середина — {esc(draft["repetitions"])}'
    else:
        ask = '<b>Скорость.</b> Кнопка или число.'
    if note:
        ask = f'{esc(note)}\n\n{ask}'
    await show(update, context, exercise_card(context, exercise, ask), reps_markup(draft, is_strength))
    return SET_REPS


async def open_feeling_prompt(update, context, exercise: tuple) -> int:
    draft = context.user_data.get('suggestion') or {}
    chosen = format_set({
        'weight': context.user_data.get('draft_weight', draft.get('weight')),
        'repetitions': context.user_data.get('draft_reps', draft.get('repetitions')),
        'time': context.user_data.get('draft_time', draft.get('time')),
        'speed': context.user_data.get('draft_speed', draft.get('speed')),
        'units': draft.get('units') or ('kg' if exercise[4] == STRENGTH else 'kph'),
        'feeling': None,
    })
    default_feeling = draft.get('feeling') or 3
    context.user_data['draft_feeling_default'] = default_feeling
    ask = (
        f'<b>{esc(chosen)}</b>\n\n'
        f'<b>Как прошло?</b> По умолчанию {format_feeling(default_feeling)}.\n'
        f'{feeling_legend_html()}'
    )
    await show(update, context, exercise_card(context, exercise, ask), feeling_keyboard())
    return SET_FEELING


async def choose_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'finish':
        return await finish_session(update, context)
    if data == 'new_exercise':
        context.user_data['new_exercise'] = {}
        await show(update, context, '<b>Название</b> тренажёра:')
        return NEW_NAME
    if data == 'next_exercise':
        await show_exercise_picker(update, context, db)
        return CHOOSE_EXERCISE
    if data == 'settings':
        return await show_settings(update, context)
    if data.startswith('ex:'):
        exercise = db.get_exercise_by_id(int(data.split(':', 1)[1]))
        if exercise is None:
            await show_exercise_picker(update, context, db, note='Упражнение не найдено.')
            return CHOOSE_EXERCISE
        session_id = context.user_data.get('session_id')
        if session_id is None:
            session = db.open_session()
            session_id = session[0]
        remember_exercise(context, exercise, session_id)
        context.user_data['editing_set_id'] = None
        context.user_data['return_to'] = None
        return await open_measure_prompt(update, context, exercise)
    if data == 'another_set':
        exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
        context.user_data['editing_set_id'] = None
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
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    draft = current_reference(db, context)
    context.user_data['editing_set_id'] = None
    is_strength = exercise[4] == STRENGTH
    if is_strength and draft.get('weight') is not None and draft.get('repetitions') is not None:
        context.user_data['draft_weight'] = float(draft['weight'])
        context.user_data['draft_reps'] = int(draft['repetitions'])
        return await open_feeling_prompt(update, context, exercise)
    if not is_strength and draft.get('time') is not None and draft.get('speed') is not None:
        context.user_data['draft_time'] = int(draft['time'])
        context.user_data['draft_speed'] = float(draft['speed'])
        return await open_feeling_prompt(update, context, exercise)
    return await open_measure_prompt(update, context, exercise)


async def delete_last(update, context) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    sets = db.get_sets_for_exercise(exercise[1], session_id=context.user_data.get('session_id'))
    if not sets:
        await show_exercise_picker(update, context, db, note='Удалять нечего.')
        return CHOOSE_EXERCISE
    db.delete_set_by_id(sets[-1][0])
    remaining = db.get_sets_for_exercise(exercise[1], session_id=context.user_data.get('session_id'))
    if not remaining:
        await show_exercise_picker(update, context, db, note='Подход удалён.')
        return CHOOSE_EXERCISE
    current_reference(db, context)
    await show(
        update, context,
        exercise_card(context, exercise, 'Последний подход удалён.'),
        after_set_keyboard(True),
    )
    return CHOOSE_EXERCISE


async def fix_last(update, context) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    sets = db.get_sets_for_exercise(exercise[1], session_id=context.user_data.get('session_id'))
    if not sets:
        await show(update, context, 'Исправлять нечего.')
        return CHOOSE_EXERCISE
    context.user_data['editing_set_id'] = sets[-1][0]
    context.user_data['return_to'] = None
    context.user_data['suggestion'] = set_tuple_to_dict(sets[-1])
    context.user_data['today_sets'] = [set_tuple_to_dict(row) for row in sets]
    return await open_measure_prompt(update, context, exercise)


async def on_weight_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    if data == 'settings':
        return await show_settings(update, context)
    if data == 'back_after':
        return_to = context.user_data.get('return_to')
        if return_to:
            workout_date, exercise_id = return_to.split('|')
            return await show_history_exercise(update, context, workout_date, int(exercise_id))
        if context.user_data.get('today_sets'):
            await show(
                update, context,
                exercise_card(context, exercise, 'Что дальше?'),
                after_set_keyboard(True),
            )
        else:
            await show_exercise_picker(update, context, db)
        return CHOOSE_EXERCISE
    _prefix, raw = data.split(':', 1)
    if context.user_data.get('exercise_type') == STRENGTH:
        context.user_data['draft_weight'] = float(raw)
    else:
        context.user_data['draft_time'] = int(float(raw))
    return await open_reps_prompt(update, context, exercise)


async def receive_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    draft = context.user_data.get('suggestion') or {}
    is_strength = exercise[4] == STRENGTH
    if text.lower() in ACCEPT_DEFAULT:
        value = draft.get('weight') if is_strength else draft.get('time')
        if value is None:
            await show(
                update, context,
                exercise_card(context, exercise, 'Нет предложения. Введи число.'),
                weight_markup(draft, is_strength),
            )
            return SET_WEIGHT
    else:
        try:
            value = float(text.replace(',', '.'))
        except ValueError:
            await show(
                update, context,
                exercise_card(context, exercise, 'Нужно число.'),
                weight_markup(draft, is_strength),
            )
            return SET_WEIGHT
    if is_strength:
        if value < 0:
            await show(
                update, context,
                exercise_card(context, exercise, 'Вес не может быть отрицательным.'),
                weight_markup(draft, True),
            )
            return SET_WEIGHT
        context.user_data['draft_weight'] = float(value)
    else:
        if int(value) <= 0:
            await show(
                update, context,
                exercise_card(context, exercise, 'Время должно быть больше нуля.'),
                weight_markup(draft, False),
            )
            return SET_WEIGHT
        context.user_data['draft_time'] = int(value)
    return await open_reps_prompt(update, context, exercise)


async def on_reps_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    if data == 'back_weight':
        return await open_measure_prompt(update, context, exercise)
    _prefix, raw = data.split(':', 1)
    if exercise[4] == STRENGTH:
        context.user_data['draft_reps'] = int(float(raw))
    else:
        context.user_data['draft_speed'] = float(raw)
    return await open_feeling_prompt(update, context, exercise)


async def receive_reps(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    draft = context.user_data.get('suggestion') or {}
    is_strength = exercise[4] == STRENGTH
    if text.lower() in ACCEPT_DEFAULT:
        value = draft.get('repetitions') if is_strength else draft.get('speed')
        if value is None:
            return await open_reps_prompt(update, context, exercise, 'Нет предложения. Введи число.')
    else:
        try:
            value = float(text.replace(',', '.'))
        except ValueError:
            return await open_reps_prompt(update, context, exercise, 'Нужно число.')
    if is_strength:
        if int(value) <= 0:
            return await open_reps_prompt(
                update, context, exercise, 'Повторения должны быть больше нуля.'
            )
        context.user_data['draft_reps'] = int(value)
    else:
        if float(value) <= 0:
            return await open_reps_prompt(
                update, context, exercise, 'Скорость должна быть больше нуля.'
            )
        context.user_data['draft_speed'] = float(value)
    return await open_feeling_prompt(update, context, exercise)


async def receive_feeling_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    if query.data == 'back_reps':
        db = get_db(context)
        exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
        return await open_reps_prompt(update, context, exercise)
    return await save_set(update, context, int(query.data.split(':', 1)[1]))


async def receive_feeling_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    if text.lower() in ACCEPT_DEFAULT:
        feeling = int(context.user_data.get('draft_feeling_default', 3))
    else:
        try:
            feeling = int(text)
        except ValueError:
            feeling = 0
        if not 1 <= feeling <= 5:
            await show(
                update, context,
                exercise_card(
                    context,
                    exercise,
                    f'Нужно число от 1 до 5.\n{feeling_legend_html()}',
                ),
                feeling_keyboard(),
            )
            return SET_FEELING
    return await save_set(update, context, feeling)


async def save_set(update, context, feeling: int) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    is_strength = exercise[4] == STRENGTH
    draft = context.user_data.get('suggestion') or {}
    if is_strength:
        error = validate_strength(context.user_data['draft_weight'], context.user_data['draft_reps'])
    else:
        error = validate_cardio(context.user_data['draft_time'], context.user_data['draft_speed'])
    if error:
        await show(update, context, exercise_card(context, exercise, error), feeling_keyboard())
        return SET_FEELING

    units = draft.get('units') or ('kg' if is_strength else 'kph')
    try:
        if context.user_data.get('editing_set_id'):
            if is_strength:
                db.update_set_by_id(
                    context.user_data['editing_set_id'],
                    weight=context.user_data['draft_weight'],
                    repetitions=context.user_data['draft_reps'],
                    units=units,
                    feeling=feeling,
                )
            else:
                db.update_set_by_id(
                    context.user_data['editing_set_id'],
                    time=context.user_data['draft_time'],
                    speed=context.user_data['draft_speed'],
                    units=units,
                    feeling=feeling,
                )
            title = 'Подход исправлен'
        else:
            if is_strength:
                db.add_set(
                    exercise[1],
                    weight=context.user_data['draft_weight'],
                    repetitions=context.user_data['draft_reps'],
                    units=units,
                    feeling=feeling,
                    session_id=context.user_data.get('session_id'),
                )
            else:
                db.add_set(
                    exercise[1],
                    time=context.user_data['draft_time'],
                    speed=context.user_data['draft_speed'],
                    units=units,
                    feeling=feeling,
                    session_id=context.user_data.get('session_id'),
                )
            title = 'Подход записан'
    except Exception as exc:
        logger.exception('Failed to save set')
        await show(
            update, context,
            exercise_card(context, exercise, humanize_error(exc)),
            feeling_keyboard(),
        )
        return SET_FEELING

    context.user_data['editing_set_id'] = None
    return_to = context.user_data.get('return_to')
    if return_to:
        workout_date, exercise_id = return_to.split('|')
        context.user_data['return_to'] = None
        return await show_history_exercise(update, context, workout_date, int(exercise_id), title)

    current_reference(db, context)
    last = context.user_data['today_sets'][-1]
    ask = f'✅ <b>{title}</b> #{len(context.user_data["today_sets"])}\n{esc(format_set(last))}'
    await show(update, context, exercise_card(context, exercise, ask), after_set_keyboard(True))
    return CHOOSE_EXERCISE


async def show_settings(update, context) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    items, legacy = parse_settings(exercise[6])
    context.user_data['settings_items'] = items
    lines = [f'<b>Настройки</b> · {esc(exercise_label(exercise))}']
    if items:
        lines.append('')
        for item in items:
            lines.append(f"{esc(item['name'])} — {esc(item['value'])}")
    elif legacy:
        lines.extend(['', esc(legacy), '', 'Новый параметр заменит этот текст.'])
    else:
        lines.append('\nПока пусто. Добавь параметр, например седло.')
    rows = []
    for index, item in enumerate(items):
        rows.append([
            InlineKeyboardButton(str(item['name']), callback_data=f'cfg:{index}'),
            InlineKeyboardButton('убрать', callback_data=f'cfgdel:{index}'),
        ])
    rows.append([InlineKeyboardButton('Добавить', callback_data='cfgadd')])
    rows.append([InlineKeyboardButton('К тренировке', callback_data='cfgback')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return SETTINGS


async def settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    items = context.user_data.get('settings_items') or []
    if data == 'cfgback':
        db = get_db(context)
        exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
        current_reference(db, context)
        can_repeat = bool(context.user_data.get('today_sets'))
        if can_repeat:
            await show(
                update, context,
                exercise_card(context, exercise, 'Что дальше?'),
                after_set_keyboard(True),
            )
        else:
            await show_exercise_picker(update, context, db)
        return CHOOSE_EXERCISE
    if data == 'cfgadd':
        context.user_data['setting_index'] = None
        await show(update, context, '<b>Название параметра</b>, например седло:')
        return SETTING_NAME
    if data.startswith('cfgdel:'):
        index = int(data.split(':', 1)[1])
        if 0 <= index < len(items):
            items.pop(index)
            _save_settings(context, items)
        return await show_settings(update, context)
    if data.startswith('cfg:'):
        index = int(data.split(':', 1)[1])
        context.user_data['setting_index'] = index
        current = items[index]['value'] if 0 <= index < len(items) else None
        await show(
            update, context,
            f"<b>{esc(items[index]['name'])}</b> — новое число:",
            _value_keyboard(current),
        )
        return SETTING_VALUE
    return SETTINGS


def _save_settings(context, items: list[dict]) -> None:
    db = get_db(context)
    exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
    db.update_machine_settings(exercise[1], dump_settings(items))
    context.user_data['settings_items'] = items


def _value_keyboard(current) -> InlineKeyboardMarkup:
    rows = option_rows(setting_value_options(current), 'cfgv')
    rows.append([InlineKeyboardButton('Назад', callback_data='cfgback')])
    return InlineKeyboardMarkup(rows)


async def setting_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    name = update.message.text.strip()
    if not name:
        await show(update, context, 'Название не может быть пустым.')
        return SETTING_NAME
    context.user_data['setting_name'] = name
    await show(update, context, f'<b>{esc(name)}</b> — число:', _value_keyboard(None))
    return SETTING_VALUE


async def setting_value_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    if query.data == 'cfgback':
        return await show_settings(update, context)
    value = float(query.data.split(':', 1)[1])
    if value == int(value):
        value = int(value)
    return await store_setting_value(update, context, value)


async def setting_value_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip().replace(',', '.')
    try:
        value = float(text)
    except ValueError:
        await show(update, context, 'Нужно число.', _value_keyboard(None))
        return SETTING_VALUE
    if value == int(value):
        value = int(value)
    return await store_setting_value(update, context, value)


async def store_setting_value(update, context, value) -> int:
    items = list(context.user_data.get('settings_items') or [])
    index = context.user_data.get('setting_index')
    if index is None:
        items.append({'name': context.user_data['setting_name'], 'value': value})
    elif 0 <= index < len(items):
        items[index]['value'] = value
    _save_settings(context, items)
    return await show_settings(update, context)


async def history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    if query is not None:
        await safe_answer(query)
    data = query.data if query else 'hist'
    db = get_db(context)

    if data in ('hist', 'hist:menu'):
        dates = db.get_all_dates()[-8:][::-1]
        if not dates:
            await show(update, context, 'Записей пока нет.', main_keyboard(db.get_open_session() is not None))
            return MENU
        rows = [[InlineKeyboardButton(item.isoformat(), callback_data=f'hd:{item.isoformat()}')] for item in dates]
        rows.append([InlineKeyboardButton('В меню', callback_data='histmenu')])
        await show(update, context, '<b>Записи</b>', InlineKeyboardMarkup(rows))
        return HISTORY

    if data == 'histmenu':
        return await cmd_start(update, context)

    if data.startswith('hddelok:'):
        workout_date = date.fromisoformat(data.split(':', 1)[1])
        db.delete_workout_by_date(workout_date)
        await show(update, context, f'Тренировка {esc(workout_date.isoformat())} удалена.')
        return await history_callback_data(update, context, 'hist')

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
        set_id = int(data.split(':', 1)[1])
        target = context.user_data.get('history_target')
        db.delete_set_by_id(set_id)
        if target:
            return await show_history_exercise(update, context, target[0], target[1], 'Подход удалён')
        return await history_callback_data(update, context, 'hist')

    if data.startswith('hdelx:'):
        _prefix, workout_date, exercise_id = data.split(':')
        exercise = db.get_exercise_by_id(int(exercise_id))
        db.delete_workout(date.fromisoformat(workout_date), exercise[1])
        return await show_history_day(update, context, workout_date, 'Упражнение убрано из дня')

    if data.startswith('hd:'):
        return await show_history_day(update, context, data.split(':', 1)[1])

    if data.startswith('he:'):
        _prefix, workout_date, exercise_id = data.split(':')
        return await show_history_exercise(update, context, workout_date, int(exercise_id))

    if data.startswith('hs:'):
        set_id = int(data.split(':', 1)[1])
        return await begin_history_edit(update, context, set_id)

    return HISTORY


async def history_callback_data(update, context, data: str) -> int:
    update.callback_query.data = data
    return await history_callback(update, context)


async def show_history_day(update, context, workout_date: str, note: str | None = None) -> int:
    db = get_db(context)
    log = db.session_log(date.fromisoformat(workout_date))
    lines = [f'<b>{esc(workout_date)}</b>']
    if note:
        lines.extend(['', esc(note)])
    buttons = []
    if not log:
        lines.append('\nПусто.')
    for item in log:
        label = item['alias'] or item['name']
        count = len(item['sets'])
        buttons.append(InlineKeyboardButton(
            f'{label} · {count}',
            callback_data=f"he:{workout_date}:{item['exercise_id']}",
        ))
    rows = grid(buttons, 1)
    rows.append([InlineKeyboardButton('Удалить день', callback_data=f'hddel:{workout_date}')])
    rows.append([InlineKeyboardButton('К датам', callback_data='hist')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return HISTORY


async def show_history_exercise(update, context, workout_date: str, exercise_id: int, note: str | None = None) -> int:
    db = get_db(context)
    log = db.session_log(date.fromisoformat(workout_date))
    item = next((entry for entry in log if entry['exercise_id'] == exercise_id), None)
    exercise = db.get_exercise_by_id(exercise_id)
    context.user_data['history_target'] = (workout_date, exercise_id)
    if item is None or exercise is None:
        return await show_history_day(update, context, workout_date, note or 'Упражнения в этот день нет')
    lines = [f'<b>{esc(item["alias"] or item["name"])}</b>', esc(workout_date)]
    if note:
        lines.extend(['', esc(note)])
    rows = []
    if not item['sets']:
        lines.append('\nПодходов нет.')
    for index, item_set in enumerate(item['sets'], 1):
        lines.append(f"{index}. {esc(format_set(item_set))}")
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
    if row is None or not target:
        await show(update, context, 'Подход не найден.')
        return HISTORY
    exercise = db.get_exercise_by_id(target[1])
    session = db.get_session_by_date(date.fromisoformat(target[0]))
    remember_exercise(context, exercise, session[0] if session else None)
    context.user_data['editing_set_id'] = set_id
    context.user_data['return_to'] = f'{target[0]}|{target[1]}'
    context.user_data['suggestion'] = set_tuple_to_dict(row)
    context.user_data['today_sets'] = []
    context.user_data['previous_last'] = None
    return await open_measure_prompt_from_draft(update, context, exercise)


async def open_measure_prompt_from_draft(update, context, exercise: tuple) -> int:
    draft = context.user_data.get('suggestion') or {}
    is_strength = exercise[4] == STRENGTH
    ask = '<b>Вес, кг.</b> Кнопка или число.' if is_strength else '<b>Время, сек.</b> Кнопка или число.'
    await show(update, context, exercise_card(context, exercise, ask), weight_markup(draft, is_strength))
    return SET_WEIGHT


async def new_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    context.user_data['new_exercise']['name'] = update.message.text.strip()
    await show(update, context, 'Псевдоним или <code>-</code>:')
    return NEW_ALIAS


async def new_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    context.user_data['new_exercise']['alias'] = None if text in ('-', '') else text
    await show(
        update, context, '<b>Тип</b>',
        InlineKeyboardMarkup([[
            InlineKeyboardButton('Силовое', callback_data='type:strength'),
            InlineKeyboardButton('Кардио', callback_data='type:cardio'),
        ]]),
    )
    return NEW_TYPE


async def new_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    exercise_type = query.data.split(':', 1)[1]
    context.user_data['new_exercise']['type'] = exercise_type
    if exercise_type == CARDIO:
        context.user_data['new_exercise']['weight_type'] = None
        context.user_data['new_exercise']['weight_step'] = None
        await show(update, context, 'Настройки текстом или <code>-</code>. Потом их можно разложить на числа.')
        return NEW_SETTINGS
    await show(
        update, context, '<b>Тип веса</b>',
        InlineKeyboardMarkup([[
            InlineKeyboardButton('Обычный', callback_data='wtype:normal'),
            InlineKeyboardButton('Поддержка', callback_data='wtype:assisted'),
        ]]),
    )
    return NEW_WEIGHT_TYPE


async def new_weight_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await safe_answer(query)
    context.user_data['new_exercise']['weight_type'] = query.data.split(':', 1)[1]
    await show(update, context, 'Шаг веса, <code>ok</code> = 2.5:')
    return NEW_STEP


async def new_step(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    if text.lower() in ACCEPT_DEFAULT or text == '-':
        step = 2.5
    else:
        try:
            step = float(text.replace(',', '.'))
        except ValueError:
            await show(update, context, 'Нужно число.')
            return NEW_STEP
        if step <= 0:
            await show(update, context, 'Шаг веса должен быть больше нуля.')
            return NEW_STEP
    context.user_data['new_exercise']['weight_step'] = step
    await show(update, context, 'Настройки или <code>-</code>:')
    return NEW_SETTINGS


async def new_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    db = get_db(context)
    text = update.message.text.strip()
    payload = context.user_data['new_exercise']
    settings = None if text in ('-', '') else text
    try:
        kwargs = {
            'exercise_name': payload['name'],
            'alias': payload.get('alias'),
            'exercise_type': payload['type'],
            'machine_settings': settings,
        }
        if payload['type'] == STRENGTH:
            kwargs['weight_type'] = payload.get('weight_type') or NORMAL
            kwargs['weight_step'] = payload.get('weight_step')
        db.add_exercise(**kwargs)
    except Exception as exc:
        logger.exception('Failed to add exercise')
        await show(update, context, humanize_error(exc))
        return MENU
    await show_exercise_picker(
        update, context, db,
        note=f"Тренажёр <b>{esc(payload['name'])}</b> добавлен.",
    )
    return CHOOSE_EXERCISE


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await show(update, context, 'Отменено. /start чтобы начать снова.')
    return ConversationHandler.END


def build_application() -> Application:
    token = os.environ.get('TELEGRAM_BOT_TOKEN')
    if not token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is not set')

    application = Application.builder().token(token).build()
    conversation = ConversationHandler(
        entry_points=[CommandHandler('start', cmd_start)],
        states={
            MENU: [CallbackQueryHandler(menu_callback)],
            CHOOSE_EXERCISE: [CallbackQueryHandler(choose_exercise)],
            SET_WEIGHT: [
                CallbackQueryHandler(on_weight_choice, pattern=r'^(w|t):|^back_after$|^settings$'),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_weight),
            ],
            SET_REPS: [
                CallbackQueryHandler(on_reps_choice, pattern=r'^(r|s):|^back_weight$'),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_reps),
            ],
            SET_FEELING: [
                CallbackQueryHandler(receive_feeling_callback, pattern=r'^feel:|^back_reps$'),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_feeling_text),
            ],
            SETTINGS: [CallbackQueryHandler(settings_callback, pattern=r'^cfg')],
            SETTING_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, setting_name)],
            SETTING_VALUE: [
                CallbackQueryHandler(setting_value_callback, pattern=r'^cfg'),
                MessageHandler(filters.TEXT & ~filters.COMMAND, setting_value_text),
            ],
            HISTORY: [CallbackQueryHandler(history_callback)],
            NEW_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, new_name)],
            NEW_ALIAS: [MessageHandler(filters.TEXT & ~filters.COMMAND, new_alias)],
            NEW_TYPE: [CallbackQueryHandler(new_type, pattern=r'^type:')],
            NEW_WEIGHT_TYPE: [CallbackQueryHandler(new_weight_type, pattern=r'^wtype:')],
            NEW_STEP: [MessageHandler(filters.TEXT & ~filters.COMMAND, new_step)],
            NEW_SETTINGS: [MessageHandler(filters.TEXT & ~filters.COMMAND, new_settings)],
        },
        fallbacks=[CommandHandler('cancel', cancel), CommandHandler('start', cmd_start)],
        allow_reentry=True,
    )
    application.add_handler(conversation)
    return application


def main() -> None:
    application = build_application()
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
