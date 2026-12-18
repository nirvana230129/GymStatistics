"""Wizard for adding a machine: name -> alias -> muscle group -> type -> weight type -> step."""

from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot_choices import humanize_error, parse_number
from database.tables.exercises import CARDIO, DEFAULT_WEIGHT_STEP, NORMAL, STRENGTH
from handlers.common import (
    ACCEPT_DEFAULT,
    MENU,
    NEW_ALIAS,
    NEW_GROUP,
    NEW_NAME,
    NEW_STEP,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers.prompts import show_exercise_picker, show_main_menu
from handlers.ui import cancel_markup, grid

logger = logging.getLogger(__name__)


def _payload(context) -> dict:
    return context.user_data.setdefault('new_exercise', {})


async def begin_new_exercise(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data['new_exercise'] = {}
    await show(update, context, '<b>Название</b> тренажёра:', cancel_markup())
    return NEW_NAME


async def new_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await safe_answer(update.callback_query)
    context.user_data.pop('new_exercise', None)
    await show_main_menu(update, context)
    return MENU


async def new_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name:
        await show(update, context, 'Название не может быть пустым.', cancel_markup())
        return NEW_NAME
    if get_db(context).get_exercise(name) is not None:
        await show(update, context, 'Такой тренажёр уже есть. Другое название:', cancel_markup())
        return NEW_NAME
    _payload(context)['name'] = name
    await show(update, context, 'Псевдоним или <code>-</code>:', cancel_markup())
    return NEW_ALIAS


async def new_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    alias = None if text in ('-', '') else text
    if alias is not None and get_db(context).get_exercise(alias) is not None:
        await show(update, context, 'Такое имя уже занято. Другой псевдоним или <code>-</code>:', cancel_markup())
        return NEW_ALIAS
    _payload(context)['alias'] = alias

    groups = get_db(context).get_muscle_groups()
    context.user_data['group_options'] = groups
    buttons = [
        InlineKeyboardButton(group, callback_data=f'grp:{index}')
        for index, group in enumerate(groups)
    ]
    keyboard = grid(buttons, 2)
    keyboard.append([InlineKeyboardButton('Без группы', callback_data='grp:-')])
    keyboard.append([InlineKeyboardButton('Отмена', callback_data='newcancel')])
    await show(
        update, context,
        '<b>Группа мышц.</b> Выбери кнопкой или напиши новую.',
        InlineKeyboardMarkup(keyboard),
    )
    return NEW_GROUP


async def _ask_type(update, context) -> int:
    await show(
        update, context, '<b>Тип</b>',
        InlineKeyboardMarkup([
            [
                InlineKeyboardButton('Силовое', callback_data='type:strength'),
                InlineKeyboardButton('Кардио', callback_data='type:cardio'),
            ],
            [InlineKeyboardButton('Отмена', callback_data='newcancel')],
        ]),
    )
    return NEW_TYPE


async def new_group_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    raw = query.data.split(':', 1)[1]
    options = context.user_data.get('group_options') or []
    group = None
    if raw != '-' and raw.isdigit() and int(raw) < len(options):
        group = options[int(raw)]
    _payload(context)['group'] = group
    return await _ask_type(update, context)


async def new_group_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    _payload(context)['group'] = None if text in ('-', '') else text
    return await _ask_type(update, context)


async def new_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    exercise_type = query.data.split(':', 1)[1]
    _payload(context)['type'] = exercise_type
    if exercise_type == CARDIO:
        return await _create(update, context)
    await show(
        update, context, '<b>Тип веса</b>',
        InlineKeyboardMarkup([
            [
                InlineKeyboardButton('Обычный', callback_data='wtype:normal'),
                InlineKeyboardButton('Поддержка', callback_data='wtype:assisted'),
            ],
            [InlineKeyboardButton('Отмена', callback_data='newcancel')],
        ]),
    )
    return NEW_WEIGHT_TYPE


async def new_weight_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    _payload(context)['weight_type'] = query.data.split(':', 1)[1]
    await show(update, context, f'Шаг веса, <code>ok</code> = {DEFAULT_WEIGHT_STEP}:', cancel_markup())
    return NEW_STEP


async def new_step(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if text.lower() in ACCEPT_DEFAULT or text == '-':
        step = DEFAULT_WEIGHT_STEP
    else:
        step = parse_number(text)
        if step is None:
            await show(update, context, 'Нужно число.', cancel_markup())
            return NEW_STEP
        if step <= 0 or step > 50:
            await show(update, context, 'Шаг веса — от 0 до 50.', cancel_markup())
            return NEW_STEP
    _payload(context)['weight_step'] = step
    return await _create(update, context)


async def _create(update, context) -> int:
    db = get_db(context)
    payload = _payload(context)
    kwargs = {
        'exercise_name': payload['name'],
        'alias': payload.get('alias'),
        'target_muscle_group': payload.get('group'),
        'exercise_type': payload['type'],
    }
    if payload['type'] == STRENGTH:
        kwargs['weight_type'] = payload.get('weight_type') or NORMAL
        kwargs['weight_step'] = payload.get('weight_step')
    try:
        db.add_exercise(**kwargs)
    except Exception as exc:
        logger.exception('Failed to add exercise')
        await show_main_menu(update, context, note=esc(humanize_error(exc)))
        return MENU
    context.user_data.pop('new_exercise', None)
    return await show_exercise_picker(
        update, context, db, note=f"Тренажёр <b>{esc(payload['name'])}</b> добавлен."
    )
