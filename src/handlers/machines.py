"""«🛠 Тренажёры»: rename, regroup, change step / weight type, archive or delete a machine."""

from __future__ import annotations

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot_choices import fmt_num, humanize_error, parse_number
from catalog import canonical_group, group_options
from database.tables.exercises import ASSISTED, BODYWEIGHT, CARDIO, NORMAL
from handlers.common import (
    MACHINE_INPUT,
    MACHINES,
    MENU,
    esc,
    get_db,
    safe_answer,
    show,
)
from handlers.new_exercise import STEP_HELP, begin_new_exercise, step_markup
from handlers.prompts import show_main_menu
from handlers.settings import show_settings
from handlers.ui import BACK, CANCEL, HOME, NEW_MACHINE, build_exercise_picker, button, cancel_markup, grid
from machine_settings import format_settings

WEIGHT_TYPE_NAMES = {
    NORMAL: 'обычный вес',
    ASSISTED: 'гравитрон (помощь)',
    BODYWEIGHT: 'свой вес',
}
FIELD_PROMPTS = {
    'name': '<b>Название</b> тренажёра — настоящее, например <i>Pec Deck</i>:',
    'alias': '<b>Псевдоним</b> — как ты называешь его сам. Напиши <code>-</code>, чтобы убрать:',
}


async def show_machines(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> int:
    db = get_db(context)
    archived = len(db.get_archived_exercises())
    footer = [[button(NEW_MACHINE, 'mxnew'), button('📋 Шаблоны', 'mxtpl')]]
    if archived:
        footer.append([button(f'🗄 Архив ({archived})', 'mxarch')])
    footer.append([button(HOME, 'mxmenu')])
    text, markup, _ids = build_exercise_picker(
        db.get_all_exercises(), prefix='mx', title='🛠 Тренажёры', footer=footer
    )
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, markup)
    return MACHINES


async def show_archive(update, context) -> int:
    db = get_db(context)
    items = db.get_archived_exercises()
    if not items:
        return await show_machines(update, context, note='Архив пуст.')
    text, markup, _ids = build_exercise_picker(
        items, prefix='mx', title='🗄 Архив',
        footer=[[button(BACK, 'mxlist')]],
    )
    await show(update, context, f'{text}\n\nВ архиве тренажёры скрыты из списков, история сохранена.', markup)
    return MACHINES


def _card_text(db, exercise) -> str:
    lines = [f'<b>{esc(exercise.label)}</b>']
    if exercise.archived:
        lines.append('🗄 В архиве')
    lines.append(f'Группа: {esc(exercise.target_muscle_group or "—")}')
    if exercise.type == CARDIO:
        kind = 'велотренажёр' if exercise.cardio_kind == 'bike' else 'дорожка'
        lines.append(f'Тип: кардио · {kind}')
    else:
        kind = WEIGHT_TYPE_NAMES.get(exercise.weight_type, exercise.weight_type)
        if exercise.bar_weight:
            step = f' · гриф {fmt_num(exercise.bar_weight)} кг · шаг блина {fmt_num(exercise.weight_step or 1.25)} кг'
        elif exercise.weight_type == BODYWEIGHT:
            step = ''
        else:
            step = f' · шаг {fmt_num(exercise.weight_step or 2.5)} кг'
        lines.append(f'Тип: силовое · {kind}{step}')
    settings = format_settings(exercise.machine_settings)
    if settings:
        lines.append(f'Настройки: {esc(settings.replace(chr(10), "; "))}')
    sets, workouts = db.exercise_usage(exercise.id)
    if sets:
        unit = 'этап.' if exercise.type == CARDIO else 'подх.'
        lines.append(f'В истории: {sets} {unit} в {workouts} трен.')
    return '\n'.join(lines)


async def show_machine(
    update, context, exercise_id: int, note: str | None = None, *, fresh: bool = False
) -> int:
    db = get_db(context)
    exercise = db.get_exercise_by_id(exercise_id)
    if exercise is None:
        return await show_machines(update, context, note='Тренажёр не найден.')
    context.user_data.pop('machine_edit', None)

    rows = [
        [button('✏️ Название', f'mxe:name:{exercise_id}'), button('✏️ Псевдоним', f'mxe:alias:{exercise_id}')],
        [button('✏️ Группа', f'mxe:group:{exercise_id}')],
    ]
    if exercise.type != CARDIO:
        rows[-1].append(button('⚖️ Тип веса', f'mxw:{exercise_id}'))
        if exercise.weight_type != BODYWEIGHT:
            rows.append([button('✏️ Шаг веса', f'mxe:step:{exercise_id}')])
    rows.append([button('📈 Прогресс', f'mxprog:{exercise_id}')])
    rows.append([button('⚙️ Настройки тренажёра', f'mxset:{exercise_id}')])
    if exercise.archived:
        rows.append([button('♻️ Вернуть из архива', f'mxunarc:{exercise_id}')])
    else:
        rows.append([button('🗄 В архив…', f'mxarc:{exercise_id}')])
    rows.append([button('🗑 Удалить навсегда…', f'mxdel:{exercise_id}')])
    rows.append([button(BACK, 'mxarch' if exercise.archived else 'mxlist')])

    text = _card_text(db, exercise)
    if note:
        text = f'{note}\n\n{text}'
    await show(update, context, text, InlineKeyboardMarkup(rows), fresh=fresh)
    return MACHINES


async def _ask_field(update, context, field: str, exercise_id: int) -> int:
    context.user_data['machine_edit'] = {'id': exercise_id, 'field': field}
    back = f'mx:{exercise_id}'
    if field == 'step':
        await show(update, context, STEP_HELP, step_markup(cancel_data=back, prefix='mxs'))
    elif field == 'group':
        groups = group_options(get_db(context).get_muscle_groups())
        context.user_data['group_options'] = groups
        buttons = [button(group, f'mxg:{index}') for index, group in enumerate(groups)]
        keyboard = grid(buttons, 2)
        keyboard.append([button('Без группы', 'mxg:-')])
        keyboard.append([button(CANCEL, back)])
        await show(
            update, context,
            '<b>Группа мышц</b> (сверху вниз). Выбери кнопкой или напиши свою.',
            InlineKeyboardMarkup(keyboard),
        )
    else:
        await show(update, context, FIELD_PROMPTS[field], cancel_markup(back))
    return MACHINE_INPUT


async def _apply(update, context, exercise_id: int, **changes) -> int:
    db = get_db(context)
    try:
        db.update_exercise(exercise_id, **changes)
    except Exception as exc:
        return await show_machine(update, context, exercise_id, note=f'⚠️ {esc(humanize_error(exc))}')
    return await show_machine(update, context, exercise_id, note='Сохранено.')


async def machines_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await safe_answer(query)
    data = query.data
    db = get_db(context)

    if data == 'mxmenu':
        await show_main_menu(update, context)
        return MENU
    if data == 'mxlist':
        return await show_machines(update, context)
    if data == 'mxarch':
        return await show_archive(update, context)
    if data == 'mxtpl':
        from handlers.templates import show_templates

        return await show_templates(update, context)
    if data == 'mxnew':
        return await begin_new_exercise(update, context, origin='machines')

    if data.startswith('mxe:'):
        _prefix, field, exercise_id = data.split(':')
        return await _ask_field(update, context, field, int(exercise_id))

    if data.startswith('mxg:'):
        edit = context.user_data.get('machine_edit') or {}
        raw = data.split(':', 1)[1]
        options = context.user_data.get('group_options') or []
        group = options[int(raw)] if raw.isdigit() and int(raw) < len(options) else None
        if 'id' not in edit:
            return await show_machines(update, context)
        return await _apply(update, context, edit['id'], target_muscle_group=group)

    if data.startswith('mxs:'):
        edit = context.user_data.get('machine_edit') or {}
        if 'id' not in edit:
            return await show_machines(update, context)
        return await _apply(update, context, edit['id'], weight_step=float(data.split(':', 1)[1]))

    if data.startswith('mxwt:'):
        _prefix, weight_type, exercise_id = data.split(':')
        return await _apply(update, context, int(exercise_id), weight_type=weight_type)

    if data.startswith('mxw:'):
        exercise_id = int(data.split(':', 1)[1])
        await show(
            update, context,
            '<b>Как считается вес?</b>\n'
            '• <b>Обычный</b> — вес на тренажёре или штанге\n'
            '• <b>Гравитрон</b> — тренажёр помогает: чем больше «вес», тем легче\n'
            '• <b>Свой вес</b> — только повторы\n\n'
            'История не меняется, но подсказки и графики пересчитаются.',
            InlineKeyboardMarkup([
                [button('Обычный', f'mxwt:{NORMAL}:{exercise_id}')],
                [button('Гравитрон (помощь)', f'mxwt:{ASSISTED}:{exercise_id}')],
                [button('Свой вес', f'mxwt:{BODYWEIGHT}:{exercise_id}')],
                [button(BACK, f'mx:{exercise_id}')],
            ]),
        )
        return MACHINES

    if data.startswith('mxset:'):
        exercise_id = int(data.split(':', 1)[1])
        context.user_data['exercise_id'] = exercise_id
        context.user_data['settings_origin'] = 'machines'
        return await show_settings(update, context)

    if data.startswith('mxarcok:'):
        exercise_id = int(data.split(':', 1)[1])
        db.set_archived(exercise_id, True)
        return await show_machines(update, context, note='Тренажёр убран в архив.')

    if data.startswith('mxarc:'):
        exercise_id = int(data.split(':', 1)[1])
        exercise = db.get_exercise_by_id(exercise_id)
        if exercise is None:
            return await show_machines(update, context)
        await show(
            update, context,
            f'Убрать <b>{esc(exercise.label)}</b> в архив?\n'
            'Он пропадёт из списков, но вся история останется. Вернуть можно в «🗄 Архив».',
            InlineKeyboardMarkup([
                [button('✅ Да, в архив', f'mxarcok:{exercise_id}')],
                [button(BACK, f'mx:{exercise_id}')],
            ]),
        )
        return MACHINES

    if data.startswith('mxunarc:'):
        exercise_id = int(data.split(':', 1)[1])
        db.set_archived(exercise_id, False)
        return await show_machine(update, context, exercise_id, note='Тренажёр возвращён.')

    if data.startswith('mxdelok:'):
        exercise_id = int(data.split(':', 1)[1])
        exercise = db.get_exercise_by_id(exercise_id)
        if exercise is not None:
            db.delete_exercise(exercise.name)
            if context.user_data.get('exercise_id') == exercise_id:
                context.user_data['exercise_id'] = None
        return await show_machines(update, context, note='Тренажёр удалён навсегда.')

    if data.startswith('mxdel:'):
        exercise_id = int(data.split(':', 1)[1])
        exercise = db.get_exercise_by_id(exercise_id)
        if exercise is None:
            return await show_machines(update, context)
        sets, workouts = db.exercise_usage(exercise_id)
        warning = (
            f'⚠️ Удалить <b>{esc(exercise.label)}</b> навсегда?\n'
            f'Вместе с ним сотрутся <b>{sets}</b> подходов в <b>{workouts}</b> тренировках. '
            'Это нельзя отменить.\n\nЛучше убрать в архив: история сохранится.'
            if sets else
            f'Удалить <b>{esc(exercise.label)}</b> навсегда? В истории он не встречается.'
        )
        await show(
            update, context, warning,
            InlineKeyboardMarkup([
                [button('🗄 В архив вместо этого', f'mxarcok:{exercise_id}')],
                [button('🗑 Да, стереть навсегда', f'mxdelok:{exercise_id}')],
                [button(BACK, f'mx:{exercise_id}')],
            ]),
        )
        return MACHINES

    if data.startswith('mxprog:'):
        from handlers.progress import send_exercise_progress

        exercise = db.get_exercise_by_id(int(data.split(':', 1)[1]))
        if exercise is None:
            return await show_machines(update, context, note='Тренажёр не найден.')
        await send_exercise_progress(update, context, exercise)
        return await show_machine(update, context, exercise.id, fresh=True)

    if data.startswith('mx:'):
        return await show_machine(update, context, int(data.split(':', 1)[1]))

    return MACHINES


async def machine_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Typed value for the field chosen in ``_ask_field``."""
    edit = context.user_data.get('machine_edit') or {}
    if 'id' not in edit:
        return await show_machines(update, context)
    exercise_id, field = edit['id'], edit['field']
    text = update.message.text.strip()

    if field == 'name':
        return await _apply(update, context, exercise_id, name=text)
    if field == 'alias':
        alias = None if text in ('-', '') else text
        clash = get_db(context).get_exercise(alias) if alias else None
        if clash is not None and clash.id != exercise_id:
            return await show_machine(update, context, exercise_id, note='⚠️ Такое имя уже занято.')
        return await _apply(update, context, exercise_id, alias=alias)
    if field == 'group':
        group = None if text in ('-', '') else canonical_group(text)
        return await _apply(update, context, exercise_id, target_muscle_group=group)
    if field == 'step':
        step = parse_number(text)
        if step is None or not 0 < step <= 50:
            await show(
                update, context, f'⚠️ Шаг — число от 0 до 50.\n\n{STEP_HELP}',
                step_markup(cancel_data=f'mx:{exercise_id}', prefix='mxs'),
            )
            return MACHINE_INPUT
        return await _apply(update, context, exercise_id, weight_step=step)
    return await show_machine(update, context, exercise_id)
