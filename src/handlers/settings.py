"""Per-exercise machine settings: a list of named numbers (seat, handle, ...)."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot_choices import parse_number, setting_value_options
from handlers.common import (
    SETTING_NAME,
    SETTING_VALUE,
    SETTINGS,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers.prompts import current_exercise, recover, show_next_step
from handlers.ui import option_rows
from machine_settings import dump_settings, parse_settings


def _value_keyboard(current) -> InlineKeyboardMarkup:
    rows = option_rows(setting_value_options(current), 'cfgv')
    rows.append([InlineKeyboardButton('Назад', callback_data='cfgback')])
    return InlineKeyboardMarkup(rows)


def _save_settings(context, exercise, items: list[dict]) -> None:
    get_db(context).update_machine_settings(exercise.name, dump_settings(items))
    context.user_data['settings_items'] = items


def _number(value: float):
    return int(value) if value == int(value) else value


async def show_settings(update, context) -> int:
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    items, legacy = parse_settings(exercise.machine_settings)
    context.user_data['settings_items'] = items
    lines = [f'<b>Настройки</b> · {esc(exercise.label)}']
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
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    items = context.user_data.get('settings_items') or []

    if data == 'cfgback':
        return await show_next_step(update, context, exercise)
    if data == 'cfgadd':
        context.user_data['setting_index'] = None
        await show(update, context, '<b>Название параметра</b>, например седло:')
        return SETTING_NAME
    if data.startswith('cfgdel:'):
        index = int(data.split(':', 1)[1])
        if 0 <= index < len(items):
            items.pop(index)
            _save_settings(context, exercise, items)
        return await show_settings(update, context)
    if data.startswith('cfg:'):
        index = int(data.split(':', 1)[1])
        if not 0 <= index < len(items):
            return await show_settings(update, context)
        context.user_data['setting_index'] = index
        await show(
            update, context,
            f"<b>{esc(items[index]['name'])}</b> — новое число:",
            _value_keyboard(items[index]['value']),
        )
        return SETTING_VALUE
    return SETTINGS


async def setting_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name:
        await show(update, context, 'Название не может быть пустым.')
        return SETTING_NAME
    context.user_data['setting_name'] = name
    await show(update, context, f'<b>{esc(name)}</b> — число:', _value_keyboard(None))
    return SETTING_VALUE


async def setting_value_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    if query.data == 'cfgback':
        return await show_settings(update, context)
    return await _store_value(update, context, _number(float(query.data.split(':', 1)[1])))


async def setting_value_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    value = parse_number(update.message.text)
    if value is None:
        await show(update, context, 'Нужно число.', _value_keyboard(None))
        return SETTING_VALUE
    return await _store_value(update, context, _number(value))


async def _store_value(update, context, value) -> int:
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    items = list(context.user_data.get('settings_items') or [])
    index = context.user_data.get('setting_index')
    if index is None:
        items.append({'name': context.user_data['setting_name'], 'value': value})
    elif 0 <= index < len(items):
        items[index]['value'] = value
    _save_settings(context, exercise, items)
    return await show_settings(update, context)
