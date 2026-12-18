"""Message text and keyboards. No I/O besides reading ``context.user_data``."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from bot_choices import (
    feeling_button_label,
    format_feeling,
    fmt_num,
    rep_options,
    speed_options,
    time_options,
    weight_options,
)
from database.models import Exercise
from handlers.common import esc
from machine_settings import format_settings


def set_dict(row) -> dict:
    return dict(row) if isinstance(row, dict) else row._asdict()


def format_set(row_or_dict) -> str:
    data = set_dict(row_or_dict)
    units = data.get('units') or ''
    feeling = data.get('feeling')
    if data.get('weight') is not None:
        reps = data.get('repetitions')
        reps_text = reps if reps is not None else '—'
        text = f"{fmt_num(data['weight'])} {units} × {reps_text}"
    else:
        speed = fmt_num(data['speed']) if data.get('speed') is not None else '?'
        text = f"{data.get('time')}с @ {speed} {units}"
    if feeling is not None:
        text += f', {format_feeling(feeling)}'
    return text


def option_rows(values, prefix: str) -> list[list[InlineKeyboardButton]]:
    buttons = [
        InlineKeyboardButton(fmt_num(value), callback_data=f'{prefix}:{fmt_num(value)}')
        for value in values
    ]
    if len(buttons) <= 3:
        return [buttons] if buttons else []
    return [buttons[:3], buttons[3:]]


def grid(buttons: list[InlineKeyboardButton], width: int = 2) -> list[list[InlineKeyboardButton]]:
    return [buttons[index:index + width] for index in range(0, len(buttons), width)]


def main_keyboard(has_open: bool) -> InlineKeyboardMarkup:
    rows = []
    if has_open:
        rows.append([InlineKeyboardButton('▶️ Продолжить', callback_data='resume')])
    else:
        rows.append([InlineKeyboardButton('▶️ Начать тренировку', callback_data='start_session')])
    rows.append([
        InlineKeyboardButton('📋 Записи', callback_data='hist'),
        InlineKeyboardButton('📈 Прогресс', callback_data='progress'),
    ])
    rows.append([InlineKeyboardButton('➕ Новый тренажёр', callback_data='new_exercise')])
    if has_open:
        rows.append([InlineKeyboardButton('⏹ Закончить', callback_data='finish')])
    return InlineKeyboardMarkup(rows)


def build_exercise_picker(
    exercises: list[Exercise],
    *,
    prefix: str = 'ex',
    service: bool = True,
    title: str = 'Выбери тренажёр',
) -> tuple[str, InlineKeyboardMarkup, list[int]]:
    """
    Left-aligned grouped list in the message body, numbered buttons below.

    Returns prompt text, keyboard and exercise ids in the same order as the numbers.
    """
    rows = sorted(
        exercises,
        key=lambda item: ((item.target_muscle_group or '\uffff').casefold(), item.label.casefold()),
    )

    lines = [f'<b>{esc(title)}</b>']
    buttons: list[InlineKeyboardButton] = []
    ordered_ids: list[int] = []
    current_group = object()

    for index, item in enumerate(rows, 1):
        group = item.target_muscle_group or 'Без группы'
        if group != current_group:
            current_group = group
            lines.extend(['', f'<b>{esc(group)}</b>'])
        lines.append(f'{index}. {esc(item.label)}')
        ordered_ids.append(item.id)
        buttons.append(InlineKeyboardButton(str(index), callback_data=f'{prefix}:{item.id}'))

    if not rows:
        lines.append('\nПока пусто. Добавь тренажёр.')

    keyboard = grid(buttons, 5)
    if service:
        keyboard.append([InlineKeyboardButton('➕ Новый тренажёр', callback_data='new_exercise')])
        keyboard.append([InlineKeyboardButton('⏹ Закончить', callback_data='finish')])
    return '\n'.join(lines), InlineKeyboardMarkup(keyboard), ordered_ids


def after_set_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('Ещё подход', callback_data='another_set')],
        [InlineKeyboardButton('Такой же', callback_data='same')],
        [
            InlineKeyboardButton('Удалить последний', callback_data='dellast'),
            InlineKeyboardButton('Исправить', callback_data='fix_last'),
        ],
        [InlineKeyboardButton('📋 Другой тренажёр', callback_data='next_exercise')],
        [
            InlineKeyboardButton('⚙️ Настройки', callback_data='settings'),
            InlineKeyboardButton('📈 Прогресс', callback_data='progress_here'),
            InlineKeyboardButton('⏹ Закончить', callback_data='finish'),
        ],
    ])


def feeling_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(feeling_button_label(number), callback_data=f'feel:{number}')
            for number in range(1, 6)
        ],
        [InlineKeyboardButton('Назад', callback_data='back_reps')],
    ])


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


def cancel_markup(callback_data: str = 'newcancel') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton('Отмена', callback_data=callback_data)]])


def exercise_card(context: ContextTypes.DEFAULT_TYPE, exercise: Exercise, ask: str) -> str:
    lines = [f'<b>{esc(exercise.label)}</b>']
    if exercise.alias and exercise.alias != exercise.name:
        lines.append(f'<code>{esc(exercise.name)}</code>')

    settings = format_settings(exercise.machine_settings)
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
