"""Message text and keyboards. No I/O besides reading ``context.user_data``.

Service buttons follow one vocabulary everywhere (always in the bottom rows):
``⬅️ Назад``, ``🏠 В меню``, ``✖️ Отмена``, ``🗑 Удалить…`` (asks to confirm),
``✅ Да``, ``➕`` add, ``✏️`` edit, ``⚙️`` settings.
"""

from __future__ import annotations

from dataclasses import dataclass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from bot_choices import (
    feeling_button_label,
    fmt_num,
    rep_options,
    speed_options,
    time_options,
    weight_options,
)
from catalog import group_sort_key
from database.models import Exercise
from duration import format_clock
from handlers.common import esc
from machine_settings import format_settings
from plates import bar_of, plate_step, to_plate
from stats import (
    MODE_BODYWEIGHT,
    MODE_BIKE,
    MODE_CARDIO,
    MODE_WEIGHT,
    exercise_mode,
    format_set_line,
)

BACK = '⬅️ Назад'
HOME = '🏠 В меню'
CANCEL = '✖️ Отмена'
YES = '✅ Да'
NEW_MACHINE = '➕ Новый тренажёр'
FINISH = '🏁 Закончить'


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data=data)


def back_row(data: str, text: str = BACK) -> list[InlineKeyboardButton]:
    return [button(text, data)]


def set_dict(row) -> dict:
    return dict(row) if isinstance(row, dict) else row._asdict()


def mode_of(exercise: Exercise | None) -> str:
    if exercise is None:
        return MODE_WEIGHT
    return exercise_mode(exercise.type, exercise.weight_type, getattr(exercise, 'cardio_kind', None))


# --- words: a cardio set is a "stage" ---

@dataclass(frozen=True)
class Terms:
    another: str
    recorded: str
    fixed: str
    deleted_last: str
    delete_last: str
    deleted: str
    nothing_to_delete: str
    nothing_to_fix: str


STRENGTH_TERMS = Terms(
    another='➕ Ещё подход',
    recorded='Подход записан',
    fixed='Подход исправлен',
    deleted_last='Последний подход удалён.',
    delete_last='🗑 Удалить последний',
    deleted='Подход удалён.',
    nothing_to_delete='Удалять нечего.',
    nothing_to_fix='Исправлять нечего.',
)
CARDIO_TERMS = Terms(
    another='➕ Ещё этап',
    recorded='Этап записан',
    fixed='Этап исправлен',
    deleted_last='Последний этап удалён.',
    delete_last='🗑 Удалить последний',
    deleted='Этап удалён.',
    nothing_to_delete='Удалять нечего.',
    nothing_to_fix='Исправлять нечего.',
)


def is_cardio_mode(mode: str) -> bool:
    return mode in (MODE_CARDIO, MODE_BIKE)


def terms_for(exercise: Exercise | None) -> Terms:
    return CARDIO_TERMS if is_cardio_mode(mode_of(exercise)) else STRENGTH_TERMS


# --- sets as text ---

def format_set(row_or_dict, exercise: Exercise | None = None) -> str:
    data = set_dict(row_or_dict)
    mode = mode_of(exercise)
    if exercise is None and data.get('weight') is None and data.get('time') is not None:
        mode = MODE_CARDIO
    bar = getattr(exercise, 'bar_weight', None) if exercise is not None else None
    return format_set_line(data, mode=mode, bar=bar)


def compact_set(row_or_dict, exercise: Exercise | None) -> str:
    """Shortest form for lists of several sets: ``40×10``, ``8``, ``3:00@6``."""
    data = set_dict(row_or_dict)
    mode = mode_of(exercise)
    if data.get('level') is not None:
        return f"{format_clock(data.get('time') or 0)}@{fmt_num(data['level'])}"
    if mode in (MODE_CARDIO, MODE_BIKE) or (data.get('weight') is None and data.get('time') is not None):
        speed = fmt_num(data['speed']) if data.get('speed') is not None else '?'
        return f"{format_clock(data.get('time') or 0)}@{speed}"
    if mode == MODE_BODYWEIGHT:
        return str(data.get('repetitions', '—'))
    reps = data.get('repetitions')
    return f"{fmt_num(data['weight'])}×{reps if reps is not None else '—'}"


# --- keyboards ---

def grid(buttons: list[InlineKeyboardButton], width: int = 2) -> list[list[InlineKeyboardButton]]:
    return [buttons[index:index + width] for index in range(0, len(buttons), width)]


def option_rows(values, prefix: str, fmt=fmt_num, per_row: int = 4) -> list[list[InlineKeyboardButton]]:
    buttons = [button(fmt(value), f'{prefix}:{fmt_num(value)}') for value in values]
    return grid(buttons, per_row)


def main_keyboard(has_open: bool) -> InlineKeyboardMarkup:
    rows = [
        [button('▶️ Продолжить' if has_open else '▶️ Начать тренировку',
                'resume' if has_open else 'start_session')],
        [button('📅 За другую дату', 'pick_date')],
        [button('📋 Записи', 'hist'), button('📈 Прогресс', 'progress')],
        [button('📊 Статистика', 'overview'), button('⚖️ Вес тела', 'bodyweight')],
        [button('🛠 Тренажёры', 'machines')],
    ]
    if has_open:
        rows.append([button(FINISH, 'finish')])
    return InlineKeyboardMarkup(rows)


def _sort_by_group(exercises: list[Exercise]) -> list[Exercise]:
    return sorted(exercises, key=lambda item: (group_sort_key(item.target_muscle_group), item.label.casefold()))


def build_exercise_picker(
    exercises: list[Exercise],
    *,
    prefix: str = 'ex',
    title: str = 'Выбери тренажёр',
    footer: list[list[InlineKeyboardButton]] | None = None,
) -> tuple[str, InlineKeyboardMarkup, list[int]]:
    """
    Grouped list (anatomical order, top of the body first) in the message body,
    numbered buttons below. Returns text, keyboard and ids in numbering order.
    """
    rows = _sort_by_group(exercises)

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
        buttons.append(button(str(index), f'{prefix}:{item.id}'))

    if not rows:
        lines.append('\nПока пусто.')

    keyboard = grid(buttons, 5)
    keyboard.extend(footer or [])
    return '\n'.join(lines), InlineKeyboardMarkup(keyboard), ordered_ids


def workout_order(exercises: list[Exercise], typical: dict[int, float]) -> list[Exercise]:
    """The user's usual order first (mean position in past workouts), the rest by muscle group."""
    return sorted(
        exercises,
        key=lambda item: (
            typical.get(item.id, 1e9),
            group_sort_key(item.target_muscle_group),
            item.label.casefold(),
        ),
    )


def build_workout_picker(
    exercises: list[Exercise],
    typical: dict[int, float],
    counts: dict[int, int],
    *,
    header: str,
    note: str | None = None,
    template: list[Exercise] | None = None,
    show_all: bool = False,
) -> tuple[str, InlineKeyboardMarkup]:
    """
    One button per exercise; done ones are ticked with the set count.

    With a ``template`` only its machines (in its order) plus anything already done today are
    listed, the rest hide behind «➕ Другие тренажёры» (``show_all``). Without one, the usual order.
    """
    ordered = workout_order(exercises, typical)
    narrowed = template is not None and not show_all
    if narrowed:
        listed = [item for item in template if not item.archived]
        listed_ids = {item.id for item in listed}
        extras = [item for item in ordered if counts.get(item.id) and item.id not in listed_ids]
        ordered = listed + extras
    elif template is not None:
        order = {item.id: index for index, item in enumerate(template)}
        ordered = sorted(ordered, key=lambda item: (order.get(item.id, len(order)),))
    text = header
    if note:
        text = f'{note}\n\n{text}'

    rows: list[list[InlineKeyboardButton]] = []
    upcoming = next((item for item in ordered if not counts.get(item.id)), None)
    if upcoming is not None:
        rows.append([button(f'▶️ По плану: {upcoming.label}', f'ex:{upcoming.id}')])
    for item in ordered:
        done = counts.get(item.id, 0)
        caption = f'✅ {item.label} · {done}' if done else item.label
        rows.append([button(caption, f'ex:{item.id}')])
    if not ordered:
        text += '\n\nПока пусто. Добавь тренажёр.'
    if template is not None:
        rows.append([button('📋 Только шаблон' if show_all else '➕ Другие тренажёры',
                            'tplless' if show_all else 'tplmore')])
    rows.append([button(NEW_MACHINE, 'new_exercise')])
    rows.append([button(FINISH, 'finish')])
    return text, InlineKeyboardMarkup(rows)


def after_set_keyboard(
    exercise: Exercise | None = None, *, rest_label: str | None = None
) -> InlineKeyboardMarkup:
    terms = terms_for(exercise)
    rows = [
        [button(terms.another, 'another_set'), button('🔁 Такой же', 'same')],
        [button('✏️ Исправить', 'fix_last'), button(terms.delete_last, 'dellast')],
    ]
    if mode_of(exercise) == MODE_BIKE:
        rows.append([button('📏 Дистанция', 'bikedist')])
    elif not is_cardio_mode(mode_of(exercise)) and rest_label:
        rows.append([button(rest_label, 'rest:cycle'), button('🔕 Выкл', 'rest:off')])
    rows.append([button('📋 Другой тренажёр', 'next_exercise')])
    rows.append([
        button('⚙️ Настройки', 'settings'),
        button('📈 Прогресс', 'progress_here'),
        button(FINISH, 'finish'),
    ])
    return InlineKeyboardMarkup(rows)


def rpm_markup(reference: dict, *, editing: bool = False) -> InlineKeyboardMarkup:
    """Bike cadence: the planned range, nearby presets, or type ``60-65``."""
    rows: list[list[InlineKeyboardButton]] = []
    low, high = reference.get('rpm_min'), reference.get('rpm_max')
    if low is not None:
        label = str(low) if not high or high == low else f'{low}-{high}'
        rows.append([button(plan_label(f'{label} об/мин', editing=editing), f'rpm:{label}')])
    presets = ['50-60', '60-65', '65-70', '70-75', '75-80']
    rows.append([button(item, f'rpm:{item}') for item in presets[:3]])
    rows.append([button(item, f'rpm:{item}') for item in presets[3:]])
    rows.append([button(BACK, 'back_reps')])
    return InlineKeyboardMarkup(rows)


def feeling_keyboard(legend_on: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [button(feeling_button_label(number), f'feel:{number}') for number in range(1, 6)],
        [
            button('🙈 Скрыть шкалу' if legend_on else '❓ Шкала', 'legend'),
            button(BACK, 'back_reps'),
        ],
    ])


def plan_label(value_text: str, *, editing: bool = False) -> str:
    return f'✅ {value_text} — {"как было" if editing else "по плану"}'


def weight_markup(exercise: Exercise, reference: dict, *, editing: bool = False) -> InlineKeyboardMarkup:
    """First prompt: weight (strength) or stage time (cardio)."""
    rows: list[list[InlineKeyboardButton]] = []
    mode = mode_of(exercise)
    if is_cardio_mode(mode):
        planned_time = reference.get('time')
        planned_second = reference.get('level') if mode == MODE_BIKE else reference.get('speed')
        if planned_time is not None and planned_second is not None and not editing:
            shown = (
                f'{format_clock(planned_time)} · сопр. {fmt_num(planned_second)}'
                if mode == MODE_BIKE
                else f'{format_clock(planned_time)} @ {fmt_num(planned_second)}'
            )
            rows.append([button(f'⚡ {shown} — как в прошлый раз', 'plan')])
        if planned_time is not None:
            rows.append([button(plan_label(format_clock(planned_time), editing=editing), f't:{planned_time}')])
        rows.extend(option_rows(time_options(planned_time), 't', fmt=lambda v: format_clock(float(v))))
    else:
        planned = reference.get('weight')
        bar = bar_of(exercise)
        if planned is not None and bar:
            planned = to_plate(planned, bar)
        if planned is not None:
            rows.append([button(plan_label(fmt_num(planned), editing=editing), f'w:{fmt_num(planned)}')])
            step = plate_step(exercise) if bar else exercise.weight_step
            rows.extend(option_rows(weight_options(planned, step), 'w'))
    rows.append([button('⚙️ Настройки', 'settings'), button(BACK, 'back_after')])
    return InlineKeyboardMarkup(rows)


def reps_markup(exercise: Exercise, reference: dict, *, editing: bool = False) -> InlineKeyboardMarkup:
    """Second prompt: reps (strength) or speed (cardio)."""
    rows: list[list[InlineKeyboardButton]] = []
    mode = mode_of(exercise)
    if mode == MODE_BIKE:
        planned = reference.get('level')
        if planned is not None:
            rows.append([button(plan_label(f'сопр. {fmt_num(planned)}', editing=editing), f's:{fmt_num(planned)}')])
        center = 4 if planned is None else planned
        rows.extend(option_rows(speed_options(center, include_center=planned is None), 's'))
        back = 'back_weight'
    elif mode == MODE_CARDIO:
        planned = reference.get('speed')
        if planned is not None:
            rows.append([button(plan_label(f'{fmt_num(planned)} км/ч', editing=editing), f's:{fmt_num(planned)}')])
        rows.extend(option_rows(speed_options(planned, include_center=planned is None), 's'))
        back = 'back_weight'
    else:
        planned = reference.get('repetitions')
        if planned is not None:
            rows.append([button(plan_label(str(planned), editing=editing), f'r:{planned}')])
        rows.extend(option_rows(rep_options(planned, include_center=planned is None), 'r'))
        back = 'back_after' if mode_of(exercise) == MODE_BODYWEIGHT else 'back_weight'
    rows.append([button(BACK, back)])
    return InlineKeyboardMarkup(rows)


def cancel_markup(callback_data: str = 'newcancel') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[button(CANCEL, callback_data)]])


def exercise_card(context: ContextTypes.DEFAULT_TYPE, exercise: Exercise, ask: str) -> str:
    lines = [f'<b>{esc(exercise.label)}</b>']

    settings = format_settings(exercise.machine_settings)
    if settings:
        lines.extend(['', '<b>Настройки</b>', esc(settings)])

    today = context.user_data.get('today_sets') or []
    if today:
        lines.extend(['', '<b>Сегодня</b>'])
        for index, item in enumerate(today, 1):
            lines.append(f'{index}. {esc(format_set(item, exercise))}')
    previous = context.user_data.get('previous_sets') or []
    if previous:
        shown = ' · '.join(esc(compact_set(item, exercise)) for item in previous[:8])
        if len(previous) > 8:
            shown += ' …'
        lines.extend(['', f'<b>Прошлый раз:</b> {shown}'])

    lines.extend(['', ask])
    return '\n'.join(lines)
