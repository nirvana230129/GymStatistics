"""Workout templates: «День ног» is a named, ordered list of machines.

At the start of a workout the user picks a day (the next one in the rotation is on top);
the workout screen then shows that template's machines in order. Templates are managed
from «🛠 Тренажёры → 📋 Шаблоны» or saved from a finished workout.
"""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from dates import short_label
from handlers.common import (
    MENU,
    TEMPLATE_INPUT,
    TEMPLATE_PICK,
    TEMPLATES,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers.machines import show_machines
from handlers.prompts import show_exercise_picker, show_main_menu
from handlers.ui import BACK, YES, build_exercise_picker, button, cancel_markup

MAX_NAME = 30
NAME_PROMPT = '<b>Название шаблона</b>, например <i>День ног</i>:'


# --- starting a workout ---

async def begin_workout(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> int:
    """After the session exists: ask which template, apply the only one, or go straight to the list."""
    db = get_db(context)
    context.user_data.pop('tpl_all', None)
    session = db.get_session_by_id(context.user_data.get('session_id') or -1)
    if session is None or db.set_counts(session.id) or db.session_template_id(session.id) is not None:
        return await show_exercise_picker(update, context, db, note=note)

    templates = db.templates()
    if len(templates) >= 2:
        return await show_template_choice(update, context, note)
    if len(templates) == 1:
        db.set_session_template(session.id, templates[0].id)
    return await show_exercise_picker(update, context, db, note=note)


async def show_template_choice(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> int:
    db = get_db(context)
    templates = db.templates()
    upcoming = db.next_template()
    lines = ['<b>Какой день?</b>']
    last = db.last_template_session()
    if last is not None:
        previous = db.get_template(last[0])
        if previous is not None:
            lines.append(f'Прошлый раз: <b>{esc(previous.name)}</b> · {esc(short_label(last[1]))}')
    if note:
        lines.insert(0, note)

    rows = []
    if upcoming is not None:
        rows.append([button(f'▶️ {upcoming.name} — по кругу', f'tpc:{upcoming.id}')])
    for item in templates:
        if upcoming is not None and item.id == upcoming.id:
            continue
        rows.append([button(f'{item.name} · {len(db.template_exercises(item.id))} упр.', f'tpc:{item.id}')])
    rows.append([button('Без шаблона', 'tpc:none')])
    rows.append([button(BACK, 'tpcback')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return TEMPLATE_PICK


async def choice_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)
    session_id = context.user_data.get('session_id')

    if data == 'tpcback':
        if session_id is not None and not db.set_counts(session_id):
            db.delete_session(session_id)  # opened a moment ago, nothing logged
        context.user_data['session_id'] = None
        await show_main_menu(update, context)
        return MENU

    raw = data.split(':', 1)[1]
    template = db.get_template(int(raw)) if raw.isdigit() else None
    if session_id is not None and db.get_session_by_id(session_id) is not None:
        db.set_session_template(session_id, template.id if template else None)
    return await show_exercise_picker(update, context, db)


# --- management ---

async def show_templates(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> int:
    db = get_db(context)
    templates = db.templates()
    lines = ['<b>📋 Шаблоны тренировок</b>']
    if templates:
        lines.append('<i>Дни идут по кругу в этом порядке.</i>\n')
    else:
        lines.append('\nШаблонов пока нет. Создай день («Ноги», «Верх») или сохрани готовую тренировку '
                     'кнопкой «💾 Сохранить как шаблон» после её завершения.')
    rows = []
    for index, item in enumerate(templates, 1):
        count = len(db.template_exercises(item.id))
        lines.append(f'{index}. {esc(item.name)} — {count} упр.')
        rows.append([button(f'{index}. {item.name}', f'tm:{item.id}')])
    rows.append([button('➕ Новый шаблон', 'tmnew')])
    rows.append([button(BACK, 'tmback')])
    text = '\n'.join(lines)
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, InlineKeyboardMarkup(rows))
    return TEMPLATES


async def show_template(update, context, template_id: int, note: str | None = None) -> int:
    db = get_db(context)
    template = db.get_template(template_id)
    if template is None:
        return await show_templates(update, context, note='Шаблон не найден.')
    items = db.template_exercises(template_id)
    order = [item.id for item in db.templates()].index(template_id) + 1

    lines = [f'<b>{esc(template.name)}</b> · {order}-й в круге']
    if note:
        lines.insert(0, note)
    if items:
        lines.append('')
    else:
        lines.append('\nПусто. Добавь тренажёры по порядку.')
    rows = []
    for index, item in enumerate(items, 1):
        mark = ' 🗄' if item.archived else ''
        lines.append(f'{index}. {esc(item.label)}{mark}')
        short = item.name if len(item.name) <= 16 else item.name[:15] + '…'
        rows.append([
            button('⬆️', f'tmiu:{template_id}:{item.id}'),
            button(f'{index}. {short}', 'tmnop'),
            button('⬇️', f'tmid:{template_id}:{item.id}'),
            button('✖️', f'tmix:{template_id}:{item.id}'),
        ])
    rows.append([button('➕ Добавить тренажёр', f'tmadd:{template_id}')])
    rows.append([button('✏️ Название', f'tmren:{template_id}')])
    rows.append([
        button('⬆️ Раньше в круге', f'tmup:{template_id}'),
        button('⬇️ Позже', f'tmdn:{template_id}'),
    ])
    rows.append([button('🗑 Удалить шаблон…', f'tmdel:{template_id}')])
    rows.append([button(BACK, 'tmlist')])
    await show(update, context, '\n'.join(lines), InlineKeyboardMarkup(rows))
    return TEMPLATES


async def show_add_picker(update, context, template_id: int, note: str | None = None) -> int:
    db = get_db(context)
    template = db.get_template(template_id)
    if template is None:
        return await show_templates(update, context, note='Шаблон не найден.')
    present = {item.id for item in db.template_exercises(template_id)}
    candidates = [item for item in db.get_all_exercises() if item.id not in present]
    if not candidates:
        return await show_template(update, context, template_id, note='Все тренажёры уже в шаблоне.')
    context.user_data['tpl_edit'] = template_id
    text, markup, _ids = build_exercise_picker(
        candidates,
        prefix='tma',
        title=f'Добавить в «{template.name}»',
        footer=[[button('✅ Готово', f'tm:{template_id}')]],
    )
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, markup)
    return TEMPLATES


async def begin_name_input(
    update, context, mode: str, *, template_id: int | None = None,
    session_id: int | None = None, origin: str = 'menu', note: str | None = None,
) -> int:
    context.user_data['tpl_input'] = {
        'mode': mode, 'id': template_id, 'session_id': session_id, 'origin': origin,
    }
    text = NAME_PROMPT
    if note:
        text = f'⚠️ {esc(note)}\n\n{text}'
    await show(update, context, text, cancel_markup('tmcancel'))
    return TEMPLATE_INPUT


async def begin_save(update, context, session_id: int, origin: str) -> int:
    """«💾 Сохранить как шаблон» from a finished workout or a history day."""
    db = get_db(context)
    if not db.session_exercise_ids(session_id):
        await show_main_menu(update, context, note='В этой тренировке нет упражнений.')
        return MENU
    return await begin_name_input(update, context, 'save', session_id=session_id, origin=origin)


async def _leave_input(update, context) -> int:
    state = context.user_data.pop('tpl_input', None) or {}
    mode, template_id = state.get('mode'), state.get('id')
    if mode == 'rename' and template_id is not None:
        return await show_template(update, context, template_id)
    if mode == 'save':
        if state.get('origin') == 'history':
            from handlers.history import show_history_day

            session = get_db(context).get_session_by_id(state.get('session_id') or -1)
            if session is not None:
                return await show_history_day(update, context, session.date)
        await show_main_menu(update, context)
        return MENU
    return await show_templates(update, context)


async def template_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db = get_db(context)
    state = context.user_data.get('tpl_input')
    if not state:
        return await show_templates(update, context)
    name = update.message.text.strip()
    retry = dict(
        template_id=state.get('id'), session_id=state.get('session_id'), origin=state.get('origin', 'menu')
    )
    if not name or len(name) > MAX_NAME:
        return await begin_name_input(
            update, context, state['mode'], note=f'Название от 1 до {MAX_NAME} символов.', **retry
        )
    try:
        if state['mode'] == 'rename':
            db.rename_template(state['id'], name)
            context.user_data.pop('tpl_input', None)
            return await show_template(update, context, state['id'], note='Переименовано.')
        if state['mode'] == 'save':
            ids = [
                exercise_id for exercise_id in db.session_exercise_ids(state['session_id'])
                if (exercise := db.get_exercise_by_id(exercise_id)) is not None and not exercise.archived
            ]
            template_id = db.create_template(name, ids)
            context.user_data.pop('tpl_input', None)
            return await show_template(update, context, template_id, note='✅ Шаблон сохранён.')
        template_id = db.create_template(name)
    except ValueError:  # the only way a checked name can still fail: it is taken
        return await begin_name_input(
            update, context, state['mode'], note='Шаблон с таким названием уже есть.', **retry
        )
    context.user_data.pop('tpl_input', None)
    return await show_add_picker(update, context, template_id, note='Шаблон создан. Выбирай тренажёры по порядку.')


async def templates_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'tmcancel':
        return await _leave_input(update, context)
    if data == 'tmnop':
        return TEMPLATES
    if data == 'tmback':
        return await show_machines(update, context)
    if data == 'tmlist':
        return await show_templates(update, context)
    if data == 'tmnew':
        return await begin_name_input(update, context, 'new')

    if data.startswith('tma:'):
        template_id = context.user_data.get('tpl_edit')
        if template_id is None or db.get_template(template_id) is None:
            return await show_templates(update, context)
        db.add_template_item(template_id, int(data.split(':', 1)[1]))
        return await show_add_picker(update, context, template_id)

    parts = data.split(':')
    action = parts[0]
    ids = [int(part) for part in parts[1:] if part.isdigit()]
    if not ids:
        return await show_templates(update, context)
    template_id = ids[0]
    if db.get_template(template_id) is None:
        return await show_templates(update, context, note='Шаблон не найден.')

    if action == 'tm':
        return await show_template(update, context, template_id)
    if action == 'tmadd':
        return await show_add_picker(update, context, template_id)
    if action == 'tmren':
        return await begin_name_input(update, context, 'rename', template_id=template_id)
    if action in ('tmiu', 'tmid') and len(ids) == 2:
        db.move_template_item(template_id, ids[1], -1 if action == 'tmiu' else 1)
        return await show_template(update, context, template_id)
    if action == 'tmix' and len(ids) == 2:
        db.remove_template_item(template_id, ids[1])
        return await show_template(update, context, template_id)
    if action in ('tmup', 'tmdn'):
        db.move_template(template_id, -1 if action == 'tmup' else 1)
        return await show_template(update, context, template_id)
    if action == 'tmdel':
        template = db.get_template(template_id)
        await show(
            update, context,
            f'Удалить шаблон «{esc(template.name)}»?\nСами тренировки и история не пострадают.',
            InlineKeyboardMarkup([
                [button(YES, f'tmdelok:{template_id}')],
                [button(BACK, f'tm:{template_id}')],
            ]),
        )
        return TEMPLATES
    if action == 'tmdelok':
        db.delete_template(template_id)
        return await show_templates(update, context, note='Шаблон удалён.')
    return await show_templates(update, context)

