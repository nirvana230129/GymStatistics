"""Per-exercise machine settings: a list of named numbers (seat, handle, ...)."""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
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
from handlers.ui import BACK, button, cancel_markup, option_rows
from machine_settings import dump_settings, parse_settings


def _value_keyboard(current) -> InlineKeyboardMarkup:
    rows = option_rows(setting_value_options(current), 'cfgv', per_row=5)
    rows.append([button(BACK, 'cfgback')])
    return InlineKeyboardMarkup(rows)


def _forget_input(context) -> None:
    context.user_data.pop('setting_name', None)
    context.user_data.pop('setting_index', None)


async def _exit_settings(update, context, exercise) -> int:
    """Back to where the settings were opened: the workout or the machine card."""
    _forget_input(context)
    if context.user_data.pop('settings_origin', None) == 'machines':
        from handlers.machines import show_machine

        return await show_machine(update, context, exercise.id)
    return await show_next_step(update, context, exercise)


def _save_settings(context, exercise, items: list[dict]) -> None:
    get_db(context).update_machine_settings(exercise.name, dump_settings(items))
    context.user_data['settings_items'] = items


def _number(value: float):
    return int(value) if value == int(value) else value


async def show_settings(update, context) -> int:
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    _forget_input(context)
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
            button(f"✏️ {item['name']}", f'cfg:{index}'),
            button('🗑', f'cfgdel:{index}'),
        ])
    rows.append([button('➕ Добавить параметр', 'cfgadd')])
    back = 'К тренажёру' if context.user_data.get('settings_origin') == 'machines' else 'К тренировке'
    rows.append([button(f'⬅️ {back}', 'cfgback')])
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
        return await _exit_settings(update, context, exercise)
    if data == 'cfgadd':
        context.user_data['setting_index'] = None
        await show(
            update, context,
            '<b>Название параметра</b>, например седло:',
            cancel_markup('cfgback'),
        )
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


async def setting_name_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Exit button of the name prompt: back to the list without saving anything."""
    await safe_answer(update.callback_query)
    _forget_input(context)
    return await show_settings(update, context)


async def setting_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name:
        await show(update, context, 'Название не может быть пустым.', cancel_markup('cfgback'))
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
        items = context.user_data.get('settings_items') or []
        index = context.user_data.get('setting_index')
        current = items[index]['value'] if index is not None and 0 <= index < len(items) else None
        title = items[index]['name'] if current is not None else context.user_data.get('setting_name', '')
        await show(
            update, context,
            f'⚠️ Нужно число.\n\n<b>{esc(title)}</b> — число:',
            _value_keyboard(current),
        )
        return SETTING_VALUE
    return await _store_value(update, context, _number(value))


async def _store_value(update, context, value) -> int:
    exercise = current_exercise(context)
    if exercise is None:
        return await recover(update, context)
    items = list(context.user_data.get('settings_items') or [])
    index = context.user_data.get('setting_index')
    if index is None:
        name = context.user_data.get('setting_name')
        if not name:
            return await show_settings(update, context)
        items.append({'name': name, 'value': value})
    elif 0 <= index < len(items):
        items[index]['value'] = value
    _save_settings(context, exercise, items)
    return await show_settings(update, context)
