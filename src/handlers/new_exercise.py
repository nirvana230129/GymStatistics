"""Wizard for adding a machine: name -> nickname -> muscle group -> type -> weight type -> step."""

from __future__ import annotations

import logging

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot_choices import STEP_CHOICES, fmt_num, humanize_error, parse_number
from catalog import CARDIO_GROUP, canonical_group, group_options
from database.tables.exercises import (
    ASSISTED,
    BIKE,
    BODYWEIGHT,
    CARDIO,
    DEFAULT_WEIGHT_STEP,
    NORMAL,
    STRENGTH,
    TREADMILL,
)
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
from handlers.ui import CANCEL, button, cancel_markup, grid

logger = logging.getLogger(__name__)

WEIGHT_TYPE_HELP = (
    '<b>Как считается вес?</b>\n'
    '• <b>Обычный</b> — вес на тренажёре или штанге\n'
    '• <b>Гравитрон</b> — тренажёр помогает: чем больше «вес», тем легче\n'
    '• <b>Свой вес</b> — подтягивания, отжимания: считаются только повторы'
)
STEP_HELP = (
    '<b>Шаг веса</b> — на сколько кг меняется вес между соседними ступенями тренажёра '
    '(или блинами). По нему бот предлагает следующий вес: плюс шаг, если было легко, '
    'и минус шаг, если было тяжело.\n\n'
    'Выбери кнопкой или напиши число.'
)


def _payload(context) -> dict:
    return context.user_data.setdefault('new_exercise', {})


async def begin_new_exercise(
    update: Update, context: ContextTypes.DEFAULT_TYPE, origin: str = 'workout'
) -> int:
    context.user_data['new_exercise'] = {}
    context.user_data['new_origin'] = origin
    await show(
        update, context,
        '<b>Название</b> тренажёра — настоящее, например <i>Pec Deck</i> или <i>Жим ногами</i>:',
        cancel_markup(),
    )
    return NEW_NAME


async def _leave(update, context, note: str | None = None) -> int:
    """Where to go after the wizard ends: the machines list or the workout screen."""
    origin = context.user_data.pop('new_origin', 'workout')
    if origin == 'machines':
        from handlers.machines import show_machines

        return await show_machines(update, context, note=note)
    if context.user_data.get('session_id') is not None:
        return await show_exercise_picker(update, context, get_db(context), note=note)
    await show_main_menu(update, context, note=note)
    return MENU


async def new_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await safe_answer(update.callback_query)
    context.user_data.pop('new_exercise', None)
    origin = context.user_data.get('new_origin', 'workout')
    if origin == 'machines':
        return await _leave(update, context)
    context.user_data.pop('new_origin', None)
    await show_main_menu(update, context)
    return MENU


async def new_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not name:
        await show(update, context, 'Название не может быть пустым.', cancel_markup())
        return NEW_NAME
    existing = get_db(context).get_exercise(name)
    if existing is not None:
        where = ' Он в архиве — верни его в «🛠 Тренажёры».' if existing.archived else ''
        await show(update, context, f'Такой тренажёр уже есть.{where}\nДругое название:', cancel_markup())
        return NEW_NAME
    _payload(context)['name'] = name
    await show(
        update, context,
        'Как ты его <b>называешь сам</b> (псевдоним)? Он будет показан в скобках. Можно пропустить.',
        InlineKeyboardMarkup([
            [button('⏭ Пропустить', 'newskip')],
            [button(CANCEL, 'newcancel')],
        ]),
    )
    return NEW_ALIAS


async def _ask_group(update, context) -> int:
    groups = group_options(get_db(context).get_muscle_groups())
    context.user_data['group_options'] = groups
    buttons = [button(group, f'grp:{index}') for index, group in enumerate(groups)]
    keyboard = grid(buttons, 2)
    keyboard.append([button('Без группы', 'grp:-')])
    keyboard.append([button(CANCEL, 'newcancel')])
    await show(
        update, context,
        '<b>Группа мышц</b> (сверху вниз). Выбери кнопкой или напиши свою.',
        InlineKeyboardMarkup(keyboard),
    )
    return NEW_GROUP


async def new_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    alias = None if text in ('-', '') else text
    if alias is not None and get_db(context).get_exercise(alias) is not None:
        await show(
            update, context,
            'Такое имя уже занято. Другой псевдоним или пропусти:',
            InlineKeyboardMarkup([
                [button('⏭ Пропустить', 'newskip')],
                [button(CANCEL, 'newcancel')],
            ]),
        )
        return NEW_ALIAS
    _payload(context)['alias'] = alias
    return await _ask_group(update, context)


async def new_alias_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await safe_answer(update.callback_query)
    _payload(context)['alias'] = None
    return await _ask_group(update, context)


async def _ask_weight_type(update, context) -> int:
    await show(
        update, context, WEIGHT_TYPE_HELP,
        InlineKeyboardMarkup([
            [button('Обычный', f'wtype:{NORMAL}')],
            [button('Гравитрон (помощь)', f'wtype:{ASSISTED}')],
            [button('Свой вес', f'wtype:{BODYWEIGHT}')],
            [button(CANCEL, 'newcancel')],
        ]),
    )
    return NEW_WEIGHT_TYPE


async def _after_group(update, context) -> int:
    """Cardio is the group itself. Everything else is a strength machine."""
    payload = _payload(context)
    if payload.get('group') == CARDIO_GROUP:
        payload['type'] = CARDIO
        await show(
            update, context,
            '<b>Кардио</b>\nКак записывать этап?',
            InlineKeyboardMarkup([
                [button('🏃 Скорость (дорожка)', f'type:{TREADMILL}')],
                [button('🚴 Сопротивление и обороты', f'type:{BIKE}')],
                [button(CANCEL, 'newcancel')],
            ]),
        )
        return NEW_TYPE
    payload['type'] = STRENGTH
    return await _ask_weight_type(update, context)


async def new_group_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    raw = query.data.split(':', 1)[1]
    options = context.user_data.get('group_options') or []
    group = None
    if raw != '-' and raw.isdigit() and int(raw) < len(options):
        group = options[int(raw)]
    _payload(context)['group'] = group
    return await _after_group(update, context)


async def new_group_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    _payload(context)['group'] = None if text in ('-', '') else canonical_group(text)
    return await _after_group(update, context)


async def new_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cardio kind. Old keyboards may still send ``type:cardio`` / ``type:strength``."""
    query = update.callback_query
    await safe_answer(query)
    choice = query.data.split(':', 1)[1]
    payload = _payload(context)
    if choice in (TREADMILL, BIKE, CARDIO):
        payload['type'] = CARDIO
        payload['cardio_kind'] = BIKE if choice == BIKE else TREADMILL
        return await _create(update, context)
    payload['type'] = STRENGTH
    return await _ask_weight_type(update, context)


def step_markup(cancel_data: str = 'newcancel', prefix: str = 'step') -> InlineKeyboardMarkup:
    """Quick choices for the weight step; the default one is highlighted."""
    buttons = []
    for value in STEP_CHOICES:
        label = f'✅ {fmt_num(value)} — обычный' if value == DEFAULT_WEIGHT_STEP else fmt_num(value)
        buttons.append(button(label, f'{prefix}:{fmt_num(value)}'))
    return InlineKeyboardMarkup([buttons, [button(CANCEL, cancel_data)]])


async def new_weight_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    weight_type = query.data.split(':', 1)[1]
    _payload(context)['weight_type'] = weight_type
    if weight_type == BODYWEIGHT:
        return await _create(update, context)
    await show(update, context, STEP_HELP, step_markup())
    return NEW_STEP


async def _finish_step(update, context, step: float) -> int:
    _payload(context)['weight_step'] = step
    return await _create(update, context)


async def new_step_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    return await _finish_step(update, context, float(query.data.split(':', 1)[1]))


async def new_step(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if text.lower() in ACCEPT_DEFAULT or text == '-':
        return await _finish_step(update, context, DEFAULT_WEIGHT_STEP)
    step = parse_number(text)
    if step is None:
        await show(update, context, f'⚠️ Нужно число.\n\n{STEP_HELP}', step_markup())
        return NEW_STEP
    if step <= 0 or step > 50:
        await show(update, context, f'⚠️ Шаг — число от 0 до 50.\n\n{STEP_HELP}', step_markup())
        return NEW_STEP
    return await _finish_step(update, context, step)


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
    else:
        kwargs['cardio_kind'] = payload.get('cardio_kind') or TREADMILL
    try:
        db.add_exercise(**kwargs)
    except Exception as exc:
        logger.exception('Failed to add exercise')
        context.user_data.pop('new_exercise', None)
        return await _leave(update, context, note=esc(humanize_error(exc)))
    context.user_data.pop('new_exercise', None)
    return await _leave(update, context, note=f"Тренажёр <b>{esc(payload['name'])}</b> добавлен.")
