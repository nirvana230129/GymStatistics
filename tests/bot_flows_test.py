"""Scenario tests for the Telegram bot without talking to Telegram."""

from __future__ import annotations

import asyncio
import importlib
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import NetworkError
from telegram.ext import ApplicationHandlerStop

from conftest import log_sets
from database.tables.exercises import ASSISTED, CARDIO, STRENGTH
from handlers import history, menu, new_exercise, progress, session
from handlers.common import (
    CHOOSE_EXERCISE,
    HISTORY,
    MENU,
    NEW_ALIAS,
    NEW_NAME,
    PROGRESS,
    SET_FEELING,
    SET_REPS,
    SET_WEIGHT,
    auth_gate,
    safe_answer,
)
from handlers.prompts import draft, open_feeling_prompt, open_measure_prompt, remember_exercise
from handlers.ui import (
    after_set_keyboard,
    build_exercise_picker,
    build_workout_picker,
    button,
    main_keyboard,
)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def allowed_user(monkeypatch):
    monkeypatch.setenv('TELEGRAM_ALLOWED_USER_ID', '42')


@pytest.fixture
def screen(monkeypatch):
    """Replace ``show`` everywhere and record the last rendered screen."""
    captured = SimpleNamespace(text=None, markup=None, fresh=False, count=0)

    async def fake_show(update, context, text, markup=None, *, fresh=False, replace=False):
        captured.text, captured.markup, captured.fresh = text, markup, fresh
        captured.count += 1
        context.user_data['prompt'] = (1, 10)

    for name in ('prompts', 'session', 'history', 'menu', 'new_exercise', 'settings', 'progress'):
        module = importlib.import_module(f'handlers.{name}')
        if hasattr(module, 'show'):
            monkeypatch.setattr(module, 'show', fake_show)
    return captured


@pytest.fixture
def seeded_db(db):
    db.add_exercise('Lat Pulldown', alias='Широчайшие', target_muscle_group='Спина', exercise_type=STRENGTH)
    db.add_exercise('Wide Pull Up', alias='Подтягивания широкие', target_muscle_group='Спина',
                    exercise_type=STRENGTH, weight_type=ASSISTED)
    db.add_exercise('Chest Press', alias='От сердца к солнцу', target_muscle_group='Грудь',
                    exercise_type=STRENGTH)
    db.add_exercise('Treadmill', alias='Дорожка', target_muscle_group='Кардио', exercise_type=CARDIO)
    return db


def _make_context(db, user_data=None):
    bot = SimpleNamespace(
        edit_message_text=AsyncMock(),
        edit_message_reply_markup=AsyncMock(),
        send_message=AsyncMock(return_value=SimpleNamespace(chat_id=1, message_id=99)),
        send_photo=AsyncMock(),
    )
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={'db': db}),
        bot=bot,
        user_data=user_data if user_data is not None else {},
    )


def _callback_update(data: str, *, answer=None):
    query = SimpleNamespace(
        data=data,
        message=SimpleNamespace(chat_id=1, message_id=10),
        answer=answer or AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    return SimpleNamespace(
        callback_query=query,
        message=None,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=1),
    )


def _text_update(text: str, user_id: int = 42):
    message = SimpleNamespace(text=text, delete=AsyncMock(), chat_id=1, message_id=11, reply_text=AsyncMock())
    return SimpleNamespace(
        callback_query=None,
        message=message,
        effective_user=SimpleNamespace(id=user_id),
        effective_chat=SimpleNamespace(id=1),
    )


def _buttons(markup):
    return [button for row in markup.inline_keyboard for button in row]


def _start_exercise(db, name, *, session_obj=None):
    exercise = db.get_exercise(name)
    session_obj = session_obj or db.open_session()
    context = _make_context(db, {'session_id': session_obj.id, 'prompt': (1, 10)})
    remember_exercise(context, exercise, session_obj.id)
    return exercise, session_obj, context


class TestExercisePicker:
    def test_grouped_list_is_anatomical_with_real_name_and_nickname(self, seeded_db):
        text, markup, ordered_ids = build_exercise_picker(seeded_db.get_all_exercises())

        assert '<b>Спина</b>' in text and '<b>Грудь</b>' in text and '<b>Кардио</b>' in text
        assert text.index('Грудь') < text.index('Спина') < text.index('Кардио')
        assert '1. Chest Press (От сердца к солнцу)' in text
        assert '2. Lat Pulldown (Широчайшие)' in text
        assert '3. Wide Pull Up (Подтягивания широкие)' in text
        assert '4. Treadmill (Дорожка)' in text

        numbers = _buttons(markup)
        assert all(button.callback_data.startswith('ex:') for button in numbers)
        assert ordered_ids == [int(button.callback_data.split(':', 1)[1]) for button in numbers]

    def test_footer_buttons_and_prefix(self, seeded_db):
        _text, markup, _ids = build_exercise_picker(
            seeded_db.get_all_exercises(), prefix='pg', footer=[[button('🏠 В меню', 'pgmenu')]]
        )
        flat = _buttons(markup)
        assert flat[-1].callback_data == 'pgmenu'
        assert all(item.callback_data.startswith('pg') for item in flat)

    def test_workout_picker_follows_the_usual_order_and_ticks_done_ones(self, seeded_db):
        exercises = {item.name: item for item in seeded_db.get_all_exercises()}
        typical = {exercises['Wide Pull Up'].id: 0.1, exercises['Lat Pulldown'].id: 4.0,
                   exercises['Treadmill'].id: 7.0}
        counts = {exercises['Wide Pull Up'].id: 3}

        text, markup = build_workout_picker(
            seeded_db.get_all_exercises(), typical, counts, header='<b>Тренировка</b>', note='Привет'
        )

        labels = [button.text for button in _buttons(markup)]
        assert text.startswith('Привет')
        assert labels[0] == '▶️ По плану: Lat Pulldown (Широчайшие)'  # first not done
        assert labels[1] == '✅ Wide Pull Up (Подтягивания широкие) · 3'
        assert labels[2:5] == ['Lat Pulldown (Широчайшие)', 'Treadmill (Дорожка)',
                               'Chest Press (От сердца к солнцу)']  # unknown order goes last
        assert labels[-2:] == ['➕ Новый тренажёр', '🏁 Закончить']

    def test_workout_picker_without_a_next_item_when_everything_is_done(self, seeded_db):
        counts = {item.id: 1 for item in seeded_db.get_all_exercises()}
        _text, markup = build_workout_picker(seeded_db.get_all_exercises(), {}, counts, header='h')
        assert not any(button.text.startswith('▶️') for button in _buttons(markup))

    def test_service_icons(self):
        main = [button.text for button in _buttons(main_keyboard(True))]
        after = [button.text for button in _buttons(after_set_keyboard())]
        assert main[0].startswith('▶️') and any(label.startswith('📅') for label in main)
        assert any(label.startswith('📋') for label in main)
        assert any(label.startswith('🛠') for label in main)
        assert not any(label.startswith('📈') for label in main)
        assert any(label.startswith('📈') for label in after)
        assert main[-1].startswith('🏁')
        assert any(label.startswith('📋') for label in after)
        assert any(label.startswith('⚙️') for label in after)
        assert any(label.startswith('🗑') for label in after)
        assert after[-1].startswith('🏁')


class TestSafeAnswer:
    def test_network_error_is_logged_not_raised(self):
        query = SimpleNamespace(answer=AsyncMock(side_effect=NetworkError('boom')))
        run(safe_answer(query))
        query.answer.assert_awaited_once()


class TestAuthGate:
    def test_stranger_is_stopped_and_told(self, allowed_user):
        update = _text_update('hi', user_id=7)
        with pytest.raises(ApplicationHandlerStop):
            run(auth_gate(update, _make_context(None)))
        update.message.reply_text.assert_awaited_once()

    def test_stranger_button_press_is_stopped(self, allowed_user):
        update = _callback_update('finish')
        update.effective_user = SimpleNamespace(id=7)
        with pytest.raises(ApplicationHandlerStop):
            run(auth_gate(update, _make_context(None)))
        update.callback_query.answer.assert_awaited_once()

    def test_owner_passes(self, allowed_user):
        assert run(auth_gate(_text_update('hi'), _make_context(None))) is None

    def test_nobody_is_allowed_when_env_is_empty(self, monkeypatch):
        monkeypatch.delenv('TELEGRAM_ALLOWED_USER_ID', raising=False)
        with pytest.raises(ApplicationHandlerStop):
            run(auth_gate(_text_update('hi'), _make_context(None)))


class TestChooseExercise:
    def test_pick_exercise_opens_weight_card(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        earlier = seeded_db.open_session(date(2025, 1, 1))
        seeded_db.add_set(exercise.name, weight=40, repetitions=10, feeling=3, session_id=earlier.id)
        seeded_db.close_session(earlier.id)
        current = seeded_db.open_session()
        context = _make_context(seeded_db, {'session_id': current.id, 'prompt': (1, 10)})

        state = run(session.choose_exercise(_callback_update(f'ex:{exercise.id}'), context))

        assert state == SET_WEIGHT
        assert 'Широчайшие' in screen.text and 'Вес' in screen.text
        assert 'None' not in screen.text
        assert context.user_data['exercise_id'] == exercise.id
        assert context.user_data['suggestion']['repetitions'] == 10

    def test_answer_network_blip_still_opens_card(self, seeded_db, monkeypatch):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        context = _make_context(seeded_db, {'session_id': seeded_db.open_session().id})
        update = _callback_update(f'ex:{exercise.id}', answer=AsyncMock(side_effect=NetworkError('x')))
        opened = {}

        async def fake_open_measure(update_obj, context_obj, exercise_row):
            opened['exercise'] = exercise_row
            return SET_WEIGHT

        monkeypatch.setattr('handlers.session.open_measure_prompt', fake_open_measure)
        assert run(session.choose_exercise(update, context)) == SET_WEIGHT
        assert opened['exercise'].id == exercise.id

    def test_stale_session_id_is_replaced(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        context = _make_context(seeded_db, {'session_id': 999})
        state = run(session.choose_exercise(_callback_update(f'ex:{exercise.id}'), context))
        assert state == SET_WEIGHT
        assert seeded_db.get_session_by_id(context.user_data['session_id']) is not None

    def test_picking_clears_the_previous_draft(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        context = _make_context(seeded_db, {'draft': {'weight': 99.0, 'reps': 7}})
        run(session.choose_exercise(_callback_update(f'ex:{exercise.id}'), context))
        assert draft(context) == {}

    def test_missing_exercise_falls_back_to_the_picker(self, seeded_db, screen):
        context = _make_context(seeded_db, {})
        state = run(session.choose_exercise(_callback_update('same'), context))
        assert state == CHOOSE_EXERCISE
        assert 'Выбери тренажёр' in screen.text

    def test_fix_and_delete_with_nothing_logged_show_the_picker(self, seeded_db, screen):
        _exercise, _session, context = _start_exercise(seeded_db, 'Lat Pulldown')

        assert run(session.fix_last(_callback_update('fix_last'), context)) == CHOOSE_EXERCISE
        assert 'Исправлять нечего' in screen.text and 'Выбери тренажёр' in screen.text

        assert run(session.delete_last(_callback_update('dellast'), context)) == CHOOSE_EXERCISE
        assert 'Удалять нечего' in screen.text


class TestRepsAndSame:
    def test_negative_reps_keeps_rep_buttons(self, seeded_db, screen):
        _exercise, _session, context = _start_exercise(seeded_db, 'Lat Pulldown')
        draft(context)['weight'] = 40.0
        context.user_data['suggestion'] = {'weight': 40.0, 'repetitions': 10, 'units': 'kg'}

        state = run(session.receive_reps(_text_update('-8'), context))

        assert state == SET_REPS
        assert 'больше нуля' in screen.text
        assert any(button.callback_data.startswith('r:') for button in _buttons(screen.markup))

    def test_fractional_reps_are_rejected(self, seeded_db, screen):
        _exercise, _session, context = _start_exercise(seeded_db, 'Lat Pulldown')
        context.user_data['suggestion'] = {'weight': 40.0, 'repetitions': 10}
        assert run(session.receive_reps(_text_update('8.5'), context)) == SET_REPS
        assert 'целое' in screen.text

    def test_nan_and_absurd_weights_are_rejected(self, seeded_db, screen):
        _exercise, _session, context = _start_exercise(seeded_db, 'Lat Pulldown')
        context.user_data['suggestion'] = {'weight': 40.0}
        for bad in ('nan', 'inf', '1000', 'abc'):
            assert run(session.receive_weight(_text_update(bad), context)) == SET_WEIGHT
            assert 'weight' not in draft(context)

    def test_same_goes_to_feeling(self, seeded_db, screen):
        exercise, current, context = _start_exercise(seeded_db, 'Lat Pulldown')
        seeded_db.add_set(exercise.name, weight=40, repetitions=10, units='kg', feeling=3, session_id=current.id)

        state = run(session.repeat_same(_callback_update('same'), context))

        assert state == SET_FEELING
        assert draft(context)['weight'] == 40.0 and draft(context)['reps'] == 10
        assert 'Как прошло' in screen.text
        assert 'могу ещё' not in screen.text  # the scale is hidden until asked for
        feel = [button for button in _buttons(screen.markup) if button.callback_data.startswith('feel:')]
        assert {button.callback_data for button in feel} == {f'feel:{n}' for n in range(1, 6)}
        assert any('😎' in button.text for button in feel)

    def test_cardio_feeling_card_does_not_show_a_stale_strength_draft(self, seeded_db, screen):
        exercise, _session, context = _start_exercise(seeded_db, 'Treadmill')
        context.user_data['draft'] = {'weight': 99.0, 'reps': 7, 'time': 180, 'speed': 8.5}
        context.user_data['suggestion'] = {}

        run(open_feeling_prompt(_callback_update('x'), context, exercise))

        assert '3:00 @ 8.5 км/ч' in screen.text
        assert '99' not in screen.text


class TestSavingSets:
    def _walk(self, db, name, weight, reps, feeling):
        exercise, current, context = _start_exercise(db, name)
        run(open_measure_prompt(_callback_update('x'), context, exercise))
        assert run(session.on_weight_choice(_callback_update(f'w:{weight}'), context)) == SET_REPS
        assert run(session.on_reps_choice(_callback_update(f'r:{reps}'), context)) == SET_FEELING
        state = run(session.receive_feeling_callback(_callback_update(f'feel:{feeling}'), context))
        return exercise, current, context, state

    def test_full_flow_saves_a_set_and_shows_it(self, seeded_db, screen):
        exercise, current, context, state = self._walk(seeded_db, 'Lat Pulldown', 42.5, 10, 4)

        assert state == CHOOSE_EXERCISE
        saved = seeded_db.get_sets_for_exercise(exercise.name, session_id=current.id)
        assert [(row.weight, row.repetitions, row.feeling) for row in saved] == [(42.5, 10, 4)]
        assert 'Подход записан' in screen.text
        assert draft(context) == {}

    def test_second_set_shows_rest_time(self, seeded_db, screen):
        exercise, _current, context, _state = self._walk(seeded_db, 'Lat Pulldown', 40, 10, 3)
        earlier = (datetime.now() - timedelta(seconds=95)).isoformat(sep=' ', timespec='seconds')
        seeded_db._cursor.execute('UPDATE Workouts SET created_at = ?', (earlier,))

        run(open_measure_prompt(_callback_update('another_set'), context, exercise))

        assert '⏱ Отдых: 1:3' in screen.text or '⏱ Отдых: 1:4' in screen.text

    def test_missing_draft_goes_back_to_weight_instead_of_crashing(self, seeded_db, screen):
        exercise, current, context = _start_exercise(seeded_db, 'Lat Pulldown')
        state = run(session.save_set(_callback_update('feel:3'), context, 3))
        assert state == SET_WEIGHT
        assert seeded_db.get_sets_for_exercise(exercise.name, session_id=current.id) == []

    def test_fixing_the_last_set_updates_it(self, seeded_db, screen):
        exercise, current, context, _state = self._walk(seeded_db, 'Lat Pulldown', 40, 10, 3)
        run(session.fix_last(_callback_update('fix_last'), context))
        run(session.on_weight_choice(_callback_update('w:45'), context))
        run(session.on_reps_choice(_callback_update('r:8'), context))
        run(session.receive_feeling_callback(_callback_update('feel:2'), context))

        saved = seeded_db.get_sets_for_exercise(exercise.name, session_id=current.id)
        assert [(row.weight, row.repetitions, row.feeling) for row in saved] == [(45.0, 8, 2)]
        assert 'Подход исправлен' in screen.text

    def test_deleting_the_only_set_returns_to_the_picker(self, seeded_db, screen):
        _exercise, _current, context, _state = self._walk(seeded_db, 'Lat Pulldown', 40, 10, 3)
        assert run(session.delete_last(_callback_update('dellast'), context)) == CHOOSE_EXERCISE
        assert 'Подход удалён' in screen.text and 'Выбери тренажёр' in screen.text


class TestFinishing:
    def test_finish_shows_a_summary_and_takes_a_snapshot(self, seeded_db, screen, tmp_path, monkeypatch):
        monkeypatch.setenv('GYM_BACKUP_DIR', str(tmp_path))
        current = log_sets(seeded_db, date.today(), 'Lat Pulldown', [(40, 10, 3), (40, 10, 5)], close=False)
        context = _make_context(seeded_db, {'session_id': current.id})

        assert run(menu.finish_session(_callback_update('finish'), context)) == MENU

        assert 'закрыта' in screen.text
        assert 'подходов: 2' in screen.text and 'объём: 800 кг' in screen.text
        assert seeded_db.get_session_by_id(current.id).status == 'closed'
        assert len(list(tmp_path.glob('gym_*.db'))) == 1

    def test_empty_workout_is_discarded(self, seeded_db, screen, tmp_path, monkeypatch):
        monkeypatch.setenv('GYM_BACKUP_DIR', str(tmp_path))
        current = seeded_db.open_session()
        context = _make_context(seeded_db, {'session_id': current.id})

        run(menu.finish_session(_callback_update('finish'), context))

        assert 'Пустая' in screen.text
        assert seeded_db.get_all_sessions() == []

    def test_finish_without_any_session(self, seeded_db, screen):
        run(menu.finish_session(_callback_update('finish'), _make_context(seeded_db, {})))
        assert 'Нет открытой' in screen.text


class TestHistory:
    def test_dates_are_paginated_newest_first(self, seeded_db, screen):
        for day in range(1, 21):
            log_sets(seeded_db, date(2025, 3, day), 'Lat Pulldown', [(40, 10, 3)])
        context = _make_context(seeded_db, {})

        assert run(history.history_callback(_callback_update('hist'), context)) == HISTORY
        first = [button.callback_data for button in _buttons(screen.markup)]
        assert first[0] == 'hd:2025-03-20'
        assert 'histp:1' in first and '1/3' in screen.text

        run(history.history_callback(_callback_update('histp:2'), context))
        last = [button.callback_data for button in _buttons(screen.markup)]
        assert 'hd:2025-03-01' in last and 'histp:1' in last and 'histp:3' not in last

    def test_empty_history_returns_to_the_menu(self, seeded_db, screen):
        assert run(history.history_callback(_callback_update('hist'), _make_context(seeded_db, {}))) == MENU

    def test_removing_an_exercise_needs_confirmation(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        log_sets(seeded_db, date(2025, 3, 1), exercise.name, [(40, 10, 3)])
        context = _make_context(seeded_db, {})

        run(history.history_callback(_callback_update(f'hdelx:2025-03-01:{exercise.id}'), context))
        assert 'Убрать' in screen.text
        assert len(seeded_db.session_log(date(2025, 3, 1))) == 1

        run(history.history_callback(_callback_update(f'hdelxok:2025-03-01:{exercise.id}'), context))
        assert seeded_db.session_log(date(2025, 3, 1)) == []

    def test_deleting_the_active_day_forgets_the_session(self, seeded_db, screen):
        current = log_sets(seeded_db, date(2025, 3, 1), 'Lat Pulldown', [(40, 10, 3)], close=False)
        log_sets(seeded_db, date(2025, 2, 1), 'Lat Pulldown', [(40, 10, 3)])
        context = _make_context(seeded_db, {'session_id': current.id})

        run(history.history_callback(_callback_update('hddelok:2025-03-01'), context))

        assert context.user_data['session_id'] is None

    def test_editing_a_past_set_keeps_the_active_session(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        log_sets(seeded_db, date(2025, 3, 1), exercise.name, [(40, 10, 3)])
        active = seeded_db.open_session(date(2025, 4, 1))
        set_id = seeded_db.get_all_workouts()[0].id
        context = _make_context(seeded_db, {
            'session_id': active.id,
            'history_target': ('2025-03-01', exercise.id),
        })

        assert run(history.begin_history_edit(_callback_update(f'hs:{set_id}'), context, set_id)) == SET_WEIGHT
        assert context.user_data['session_id'] == active.id
        assert context.user_data['editing_set_id'] == set_id


class TestNewExercise:
    def test_duplicate_name_is_rejected_immediately(self, seeded_db, screen):
        context = _make_context(seeded_db, {})
        assert run(new_exercise.new_name(_text_update('Lat Pulldown'), context)) == NEW_NAME
        assert 'уже есть' in screen.text

    def test_wizard_creates_exercise_with_a_muscle_group(self, seeded_db, screen):
        context = _make_context(seeded_db, {'session_id': seeded_db.open_session().id})
        run(new_exercise.begin_new_exercise(_callback_update('new_exercise'), context))
        assert run(new_exercise.new_name(_text_update('Leg Press'), context)) == NEW_ALIAS
        run(new_exercise.new_alias(_text_update('Жим ногами'), context))
        groups = [button.text for button in _buttons(screen.markup)]
        assert groups[:4] == ['Шея', 'Плечи', 'Грудь', 'Спина'] and 'Без группы' in groups

        run(new_exercise.new_group_text(_text_update('Квадрицепс'), context))
        run(new_exercise.new_weight_type(_callback_update('wtype:normal'), context))
        state = run(new_exercise.new_step(_text_update('5'), context))

        created = seeded_db.get_exercise('Leg Press')
        assert state == CHOOSE_EXERCISE
        assert (created.alias, created.target_muscle_group, created.weight_step) == ('Жим ногами', 'Квадрицепс', 5.0)

    def test_cancel_returns_to_the_menu(self, seeded_db, screen):
        context = _make_context(seeded_db, {'new_exercise': {'name': 'x'}})
        assert run(new_exercise.new_cancel(_callback_update('newcancel'), context)) == MENU
        assert 'new_exercise' not in context.user_data


class TestProgress:
    def test_chart_is_sent_when_there_are_two_sessions(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        log_sets(seeded_db, date(2025, 3, 1), exercise.name, [(40, 10, 3)])
        log_sets(seeded_db, date(2025, 3, 8), exercise.name, [(42.5, 10, 4)])
        context = _make_context(seeded_db, {})

        state = run(progress.progress_callback(_callback_update(f'pg:{exercise.id}'), context))

        assert state == PROGRESS
        context.bot.send_photo.assert_awaited_once()
        caption = context.bot.send_photo.await_args.kwargs['caption']
        assert 'Рекорд' in caption and '42.5' in caption
        assert screen.fresh is True

    def test_single_session_falls_back_to_text(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        log_sets(seeded_db, date(2025, 3, 1), exercise.name, [(40, 10, 3)])
        context = _make_context(seeded_db, {})

        run(progress.progress_callback(_callback_update(f'pg:{exercise.id}'), context))

        context.bot.send_photo.assert_not_awaited()
        assert 'две тренировки' in context.bot.send_message.await_args.kwargs['text']

    def test_cardio_progress_does_not_crash(self, seeded_db, screen):
        exercise = seeded_db.get_exercise('Treadmill')
        for day in (1, 8):
            current = seeded_db.open_session(date(2025, 3, day))
            seeded_db.add_set(exercise.name, time=300, speed=8.0 + day / 10, feeling=3, session_id=current.id)
            seeded_db.close_session(current.id)
        context = _make_context(seeded_db, {})

        run(progress.progress_callback(_callback_update(f'pg:{exercise.id}'), context))

        context.bot.send_photo.assert_awaited_once()
