"""
Telegram bot for logging gym sets between approaches.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from database.database import Database
from database.suggestion import adjust_weight
from database.tables.exercises import STRENGTH, CARDIO, NORMAL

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
    EDIT_SETTINGS,
    NEW_NAME,
    NEW_ALIAS,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    NEW_STEP,
    NEW_SETTINGS,
) = range(12)


def _allowed_user_ids() -> set[int]:
    raw = os.environ.get('TELEGRAM_ALLOWED_USER_ID', '')
    ids: set[int] = set()
    for part in raw.split(','):
        part = part.strip()
        if part:
            ids.add(int(part))
    return ids


def _db_path() -> str:
    return os.environ.get(
        'GYM_DB_PATH',
        str(Path(__file__).resolve().parent / 'database' / 'gym_tracker.db'),
    )


def get_db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    if 'db' not in context.application.bot_data:
        context.application.bot_data['db'] = Database(_db_path())
    return context.application.bot_data['db']


async def ensure_authorized(update: Update) -> bool:
    allowed = _allowed_user_ids()
    user = update.effective_user
    if not allowed or user is None or user.id not in allowed:
        if update.message:
            await update.message.reply_text('Доступ запрещён.')
        elif update.callback_query:
            await update.callback_query.answer('Доступ запрещён.', show_alert=True)
        return False
    return True


def exercise_label(row: tuple) -> str:
    alias = row[2]
    return alias or row[1]


def format_set(row_or_dict) -> str:
    if isinstance(row_or_dict, dict):
        weight = row_or_dict.get('weight')
        repetitions = row_or_dict.get('repetitions')
        time_val = row_or_dict.get('time')
        speed = row_or_dict.get('speed')
        units = row_or_dict.get('units') or ''
        feeling = row_or_dict.get('feeling')
    else:
        # id, schedule_id, feeling, position, weight, repetitions, time, speed, units
        feeling = row_or_dict[2]
        weight = row_or_dict[4]
        repetitions = row_or_dict[5]
        time_val = row_or_dict[6]
        speed = row_or_dict[7]
        units = row_or_dict[8] or ''

    if weight is not None:
        text = f'{weight} {units} × {repetitions}'
    else:
        text = f'{time_val}с @ {speed} {units}'
    if feeling is not None:
        text += f', ощущение {feeling}'
    return text


def main_keyboard(has_open: bool) -> InlineKeyboardMarkup:
    rows = []
    if has_open:
        rows.append([InlineKeyboardButton('Продолжить тренировку', callback_data='resume')])
        rows.append([InlineKeyboardButton('Закончить тренировку', callback_data='finish')])
    else:
        rows.append([InlineKeyboardButton('Начать тренировку', callback_data='start_session')])
    rows.append([InlineKeyboardButton('Новый тренажёр', callback_data='new_exercise')])
    return InlineKeyboardMarkup(rows)


def after_set_keyboard(is_strength: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton('Ещё подход', callback_data='another_set')],
    ]
    if is_strength:
        rows.append([
            InlineKeyboardButton('След. тяжелее', callback_data='heavier'),
            InlineKeyboardButton('След. легче', callback_data='lighter'),
        ])
    else:
        rows.append([InlineKeyboardButton('Повторить прошлый интервал', callback_data='repeat_interval')])
    rows.extend([
        [InlineKeyboardButton('Следующий тренажёр', callback_data='next_exercise')],
        [InlineKeyboardButton('Исправить последний', callback_data='fix_last')],
        [InlineKeyboardButton('Изменить настройки', callback_data='edit_settings')],
        [InlineKeyboardButton('Закончить', callback_data='finish')],
    ])
    return InlineKeyboardMarkup(rows)


def feeling_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(str(i), callback_data=f'feel:{i}') for i in range(1, 6)
    ]])


def exercises_keyboard(db: Database) -> InlineKeyboardMarkup:
    rows = []
    for row in db.get_all_exercises():
        rows.append([
            InlineKeyboardButton(
                exercise_label(row),
                callback_data=f'ex:{row[0]}',
            )
        ])
    rows.append([InlineKeyboardButton('Новый тренажёр', callback_data='new_exercise')])
    rows.append([InlineKeyboardButton('Закончить', callback_data='finish')])
    return InlineKeyboardMarkup(rows)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    db = get_db(context)
    open_session = db.get_open_session()
    text = 'GymStatistics бот.\nОщущения: 1 — тяжело, 3 — в самый раз, 5 — легко.'
    if open_session:
        text += f'\nОткрыта тренировка на {open_session[1]}.'
    await update.message.reply_text(text, reply_markup=main_keyboard(open_session is not None))
    return MENU


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END

    query = update.callback_query
    await query.answer()
    db = get_db(context)
    data = query.data

    if data == 'start_session':
        session = db.open_session()
        context.user_data['session_id'] = session[0]
        await query.edit_message_text(
            f'Тренировка {session[1]} открыта. Выбери тренажёр:',
            reply_markup=exercises_keyboard(db),
        )
        return CHOOSE_EXERCISE

    if data == 'resume':
        session = db.get_open_session()
        if session is None:
            session = db.open_session()
        context.user_data['session_id'] = session[0]
        await query.edit_message_text(
            f'Продолжаем {session[1]}. Выбери тренажёр:',
            reply_markup=exercises_keyboard(db),
        )
        return CHOOSE_EXERCISE

    if data == 'finish':
        try:
            closed = db.close_session(context.user_data.get('session_id'))
            text = f'Тренировка {closed[1]} закрыта.'
        except ValueError:
            text = 'Нет открытой тренировки.'
        context.user_data.clear()
        await query.edit_message_text(text, reply_markup=main_keyboard(False))
        return MENU

    if data == 'new_exercise':
        context.user_data['new_exercise'] = {}
        await query.edit_message_text('Название тренажёра:')
        return NEW_NAME

    return MENU


async def _prepare_exercise_prompt(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    exercise_id: int,
    weight_override: float | None = None,
) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(exercise_id)
    if exercise is None:
        await update.effective_message.reply_text('Упражнение не найдено.')
        return CHOOSE_EXERCISE

    session_id = context.user_data.get('session_id')
    if session_id is None:
        session = db.open_session()
        session_id = session[0]
        context.user_data['session_id'] = session_id

    context.user_data['exercise_id'] = exercise_id
    context.user_data['exercise_name'] = exercise[1]
    context.user_data['exercise_type'] = exercise[4]
    context.user_data['weight_type'] = exercise[5]
    context.user_data['weight_step'] = exercise[7]
    context.user_data['fixing'] = False

    suggestion = db.get_suggestion(exercise[1], session_id=session_id) or {}
    if weight_override is not None:
        suggestion = dict(suggestion)
        suggestion['weight'] = weight_override

    context.user_data['suggestion'] = suggestion

    lines = [f'{exercise_label(exercise)} ({exercise[1]})']
    if exercise[6]:
        lines.append(f'Настройки: {exercise[6]}')
    previous = db.get_previous_sets(exercise[1], before_session_id=session_id)
    if previous:
        lines.append(f'Прошлый последний: {format_set(previous[-1])}')
    if suggestion:
        if exercise[4] == STRENGTH and suggestion.get('weight') is not None:
            lines.append(
                f'Предложение: {suggestion["weight"]} {suggestion.get("units") or "kg"} '
                f'× {suggestion.get("repetitions")}'
            )
        elif suggestion.get('time') is not None:
            lines.append(
                f'Предложение: {suggestion["time"]}с @ {suggestion.get("speed")} '
                f'{suggestion.get("units") or "kph"}'
            )

    is_strength = exercise[4] == STRENGTH
    if is_strength:
        proposed = suggestion.get('weight')
        lines.append(
            'Вес (отправь число'
            + (f' или ok = {proposed}' if proposed is not None else '')
            + '):'
        )
        prompt = '\n'.join(lines)
        if update.callback_query:
            await update.callback_query.edit_message_text(prompt)
        else:
            await update.effective_message.reply_text(prompt)
        return SET_WEIGHT

    proposed_time = suggestion.get('time')
    lines.append(
        'Время в секундах'
        + (f' (ok = {proposed_time})' if proposed_time is not None else '')
        + ':'
    )
    prompt = '\n'.join(lines)
    if update.callback_query:
        await update.callback_query.edit_message_text(prompt)
    else:
        await update.effective_message.reply_text(prompt)
    return SET_WEIGHT


async def choose_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END

    query = update.callback_query
    await query.answer()
    db = get_db(context)
    data = query.data

    if data == 'finish':
        return await menu_callback(update, context)
    if data == 'new_exercise':
        context.user_data['new_exercise'] = {}
        await query.edit_message_text('Название тренажёра:')
        return NEW_NAME
    if data.startswith('ex:'):
        exercise_id = int(data.split(':', 1)[1])
        return await _prepare_exercise_prompt(update, context, exercise_id)

    if data == 'another_set':
        return await _prepare_exercise_prompt(
            update, context, context.user_data['exercise_id']
        )
    if data in ('heavier', 'lighter'):
        exercise = db.get_exercise_by_id(context.user_data['exercise_id'])
        suggestion = context.user_data.get('suggestion') or {}
        current = suggestion.get('weight')
        if current is None:
            sets = db.get_sets_for_exercise(
                exercise[1], session_id=context.user_data.get('session_id')
            )
            current = sets[-1][4] if sets else 0
        next_weight = adjust_weight(
            float(current),
            exercise[5],
            exercise[7] or 2.5,
            heavier=(data == 'heavier'),
        )
        return await _prepare_exercise_prompt(
            update, context, exercise[0], weight_override=next_weight
        )
    if data == 'repeat_interval':
        return await _prepare_exercise_prompt(
            update, context, context.user_data['exercise_id']
        )
    if data == 'next_exercise':
        await query.edit_message_text(
            'Выбери тренажёр:',
            reply_markup=exercises_keyboard(db),
        )
        return CHOOSE_EXERCISE
    if data == 'fix_last':
        context.user_data['fixing'] = True
        return await _prepare_exercise_prompt(
            update, context, context.user_data['exercise_id']
        )
    if data == 'edit_settings':
        await query.edit_message_text('Новые настройки тренажёра (пусто = очистить):')
        return EDIT_SETTINGS

    return CHOOSE_EXERCISE


async def receive_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END

    text = update.message.text.strip()
    suggestion = context.user_data.get('suggestion') or {}
    is_strength = context.user_data.get('exercise_type') == STRENGTH

    if text == '' or text.lower() in ('ok', 'да', '+'):
        value = suggestion.get('weight') if is_strength else suggestion.get('time')
        if value is None:
            await update.message.reply_text('Нет предложения, введи число.')
            return SET_WEIGHT
    else:
        try:
            value = float(text.replace(',', '.'))
            if not is_strength:
                value = int(value)
        except ValueError:
            await update.message.reply_text('Нужно число.')
            return SET_WEIGHT

    if is_strength:
        context.user_data['draft_weight'] = float(value)
        proposed = suggestion.get('repetitions')
        tip = f'Повторения' + (f' (ok = {proposed})' if proposed is not None else '') + ':'
        await update.message.reply_text(tip)
    else:
        context.user_data['draft_time'] = int(value)
        proposed = suggestion.get('speed')
        tip = f'Скорость' + (f' (ok = {proposed})' if proposed is not None else '') + ':'
        await update.message.reply_text(tip)
    return SET_REPS


async def receive_reps(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END

    text = update.message.text.strip()
    suggestion = context.user_data.get('suggestion') or {}
    is_strength = context.user_data.get('exercise_type') == STRENGTH

    if text == '' or text.lower() in ('ok', 'да', '+'):
        value = suggestion.get('repetitions') if is_strength else suggestion.get('speed')
        if value is None:
            await update.message.reply_text('Нет предложения, введи число.')
            return SET_REPS
    else:
        try:
            value = float(text.replace(',', '.'))
            if is_strength:
                value = int(value)
        except ValueError:
            await update.message.reply_text('Нужно число.')
            return SET_REPS

    if is_strength:
        context.user_data['draft_reps'] = int(value)
    else:
        context.user_data['draft_speed'] = float(value)

    proposed_feeling = suggestion.get('feeling') or 3
    context.user_data['draft_feeling_default'] = proposed_feeling
    await update.message.reply_text(
        f'Ощущение (1 тяжело .. 5 легко), по умолчанию {proposed_feeling}:',
        reply_markup=feeling_keyboard(),
    )
    return SET_FEELING


async def receive_feeling_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    feeling = int(query.data.split(':', 1)[1])
    return await _save_set(update, context, feeling, via_callback=True)


async def receive_feeling_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    if text == '' or text.lower() in ('ok', 'да', '+'):
        feeling = context.user_data.get('draft_feeling_default', 3)
    else:
        try:
            feeling = int(text)
        except ValueError:
            await update.message.reply_text('Нужно число от 1 до 5.')
            return SET_FEELING
        if not 1 <= feeling <= 5:
            await update.message.reply_text('Нужно число от 1 до 5.')
            return SET_FEELING
    return await _save_set(update, context, feeling, via_callback=False)


async def _save_set(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    feeling: int,
    via_callback: bool,
) -> int:
    db = get_db(context)
    exercise_name = context.user_data['exercise_name']
    session_id = context.user_data['session_id']
    is_strength = context.user_data.get('exercise_type') == STRENGTH
    fixing = context.user_data.get('fixing', False)

    try:
        if fixing:
            if is_strength:
                db.update_last_set(
                    exercise_name,
                    session_id=session_id,
                    weight=context.user_data['draft_weight'],
                    repetitions=context.user_data['draft_reps'],
                    feeling=feeling,
                )
            else:
                db.update_last_set(
                    exercise_name,
                    session_id=session_id,
                    time=context.user_data['draft_time'],
                    speed=context.user_data['draft_speed'],
                    feeling=feeling,
                )
            action = 'Исправлен'
        else:
            if is_strength:
                db.add_set(
                    exercise_name,
                    weight=context.user_data['draft_weight'],
                    repetitions=context.user_data['draft_reps'],
                    feeling=feeling,
                    session_id=session_id,
                )
            else:
                db.add_set(
                    exercise_name,
                    time=context.user_data['draft_time'],
                    speed=context.user_data['draft_speed'],
                    feeling=feeling,
                    session_id=session_id,
                )
            action = 'Записан'

        sets = db.get_sets_for_exercise(exercise_name, session_id=session_id)
        last = sets[-1]
        text = f'{action} подход #{len(sets)}: {format_set(last)}'
        markup = after_set_keyboard(is_strength)
        if via_callback:
            await update.callback_query.edit_message_text(text, reply_markup=markup)
        else:
            await update.message.reply_text(text, reply_markup=markup)
        context.user_data['fixing'] = False
        return CHOOSE_EXERCISE
    except Exception as exc:
        message = f'Ошибка: {exc}'
        if via_callback:
            await update.callback_query.edit_message_text(message)
        else:
            await update.message.reply_text(message)
        return MENU


async def edit_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    db = get_db(context)
    settings = update.message.text.strip() or None
    db.update_machine_settings(context.user_data['exercise_name'], settings)
    await update.message.reply_text(
        'Настройки обновлены.',
        reply_markup=after_set_keyboard(context.user_data.get('exercise_type') == STRENGTH),
    )
    return CHOOSE_EXERCISE


async def new_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    context.user_data['new_exercise']['name'] = update.message.text.strip()
    await update.message.reply_text('Псевдоним (или - чтобы пропустить):')
    return NEW_ALIAS


async def new_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    context.user_data['new_exercise']['alias'] = None if text in ('-', '') else text
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton('Силовое', callback_data='type:strength'),
        InlineKeyboardButton('Кардио', callback_data='type:cardio'),
    ]])
    await update.message.reply_text('Тип:', reply_markup=keyboard)
    return NEW_TYPE


async def new_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    exercise_type = query.data.split(':', 1)[1]
    context.user_data['new_exercise']['type'] = exercise_type
    if exercise_type == CARDIO:
        context.user_data['new_exercise']['weight_type'] = None
        context.user_data['new_exercise']['weight_step'] = None
        await query.edit_message_text('Настройки тренажёра (или -):')
        return NEW_SETTINGS

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton('Обычный вес', callback_data='wtype:normal'),
        InlineKeyboardButton('Поддержка', callback_data='wtype:assisted'),
    ]])
    await query.edit_message_text('Тип веса:', reply_markup=keyboard)
    return NEW_WEIGHT_TYPE


async def new_weight_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data['new_exercise']['weight_type'] = query.data.split(':', 1)[1]
    await query.edit_message_text('Шаг веса (ok = 2.5):')
    return NEW_STEP


async def new_step(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_authorized(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    if text in ('', '-', 'ok'):
        step = 2.5
    else:
        try:
            step = float(text.replace(',', '.'))
        except ValueError:
            await update.message.reply_text('Нужно число.')
            return NEW_STEP
    context.user_data['new_exercise']['weight_step'] = step
    await update.message.reply_text('Настройки тренажёра (или -):')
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
        await update.message.reply_text(
            f"Тренажёр '{payload['name']}' добавлен.",
            reply_markup=exercises_keyboard(db),
        )
        return CHOOSE_EXERCISE
    except Exception as exc:
        await update.message.reply_text(f'Ошибка: {exc}')
        return MENU


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text('Отменено. /start чтобы начать снова.')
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
            SET_WEIGHT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_weight)],
            SET_REPS: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_reps)],
            SET_FEELING: [
                CallbackQueryHandler(receive_feeling_callback, pattern=r'^feel:'),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_feeling_text),
            ],
            EDIT_SETTINGS: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_settings)],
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
