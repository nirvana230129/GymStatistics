"""Scenario tests for the Telegram bot without talking to Telegram."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import NetworkError

from src.bot import (
    SET_FEELING,
    SET_REPS,
    SET_WEIGHT,
    after_set_keyboard,
    build_exercise_picker,
    choose_exercise,
    main_keyboard,
    receive_reps,
    remember_exercise,
    repeat_same,
    safe_answer,
)
from src.database.tables.exercises import STRENGTH


@pytest.fixture
def allowed_user(monkeypatch):
    monkeypatch.setenv('TELEGRAM_ALLOWED_USER_ID', '42')


@pytest.fixture
def seeded_db(db):
    db.add_exercise(
        'Lat Pulldown',
        alias='Широчайшие',
        target_muscle_group='Спина',
        exercise_type=STRENGTH,
    )
    db.add_exercise(
        'Wide Pull Up',
        alias='Подтягивания широкие',
        target_muscle_group='Спина',
        exercise_type=STRENGTH,
    )
    db.add_exercise(
        'Chest Press',
        alias='От сердца к солнцу',
        target_muscle_group='Грудь',
        exercise_type=STRENGTH,
    )
    return db


def _make_context(db, user_data=None):
    application = SimpleNamespace(bot_data={'db': db})
    bot = SimpleNamespace(
        edit_message_text=AsyncMock(),
        send_message=AsyncMock(return_value=SimpleNamespace(chat_id=1, message_id=99)),
    )
    return SimpleNamespace(
        application=application,
        bot=bot,
        user_data=user_data if user_data is not None else {},
    )


def _callback_update(data: str, *, answer=None):
    message = SimpleNamespace(chat_id=1, message_id=10)
    query = SimpleNamespace(
        data=data,
        message=message,
        answer=answer or AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    return SimpleNamespace(
        callback_query=query,
        message=None,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=1),
    )


def _text_update(text: str):
    message = SimpleNamespace(
        text=text,
        delete=AsyncMock(),
        chat_id=1,
        message_id=11,
    )
    return SimpleNamespace(
        callback_query=None,
        message=message,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=1),
    )


class TestExercisePicker:
    def test_grouped_list_and_service_buttons(self, seeded_db):
        text, markup, ordered_ids = build_exercise_picker(seeded_db.get_all_exercises())

        assert '<b>Спина</b>' in text
        assert '<b>Грудь</b>' in text
        assert 'Широчайшие' in text
        assert 'Подтягивания широкие' in text
        assert 'От сердца к солнцу' in text
        assert text.index('Грудь') < text.index('Спина')
        assert '1. От сердца к солнцу' in text
        assert '2. Подтягивания широкие' in text
        assert '3. Широчайшие' in text

        flat = [button for row in markup.inline_keyboard for button in row]
        number_buttons = [button for button in flat if button.text.isdigit()]
        service_buttons = [button for button in flat if not button.text.isdigit()]

        assert [button.text for button in number_buttons] == ['1', '2', '3']
        assert all(button.callback_data.startswith('ex:') for button in number_buttons)
        assert ordered_ids == [int(button.callback_data.split(':', 1)[1]) for button in number_buttons]

        service_texts = [button.text for button in service_buttons]
        assert any(label.startswith('➕') for label in service_texts)
        assert any(label.startswith('⏹') for label in service_texts)

    def test_main_and_after_set_service_icons(self):
        main = [button.text for row in main_keyboard(True).inline_keyboard for button in row]
        after = [button.text for row in after_set_keyboard(True).inline_keyboard for button in row]
        assert any(label.startswith('▶️') for label in main)
        assert any(label.startswith('⏹') for label in main)
        assert any(label.startswith('📋') for label in after)
        assert any(label.startswith('⏹') for label in after)
        assert any(label.startswith('⚙️') for label in after)


class TestSafeAnswer:
    def test_network_error_is_logged_not_raised(self):
        query = SimpleNamespace(answer=AsyncMock(side_effect=NetworkError('boom')))
        asyncio.run(safe_answer(query))
        query.answer.assert_awaited_once()


class TestChooseExerciseScenarios:
    def test_pick_back_exercise_opens_weight_card(self, seeded_db, allowed_user, monkeypatch):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        earlier = seeded_db.open_session()
        seeded_db.add_set(
            exercise[1],
            weight=40,
            repetitions=10,
            units='kg',
            feeling=3,
            session_id=earlier[0],
        )
        seeded_db.close_session(earlier[0])
        session = seeded_db.open_session()
        context = _make_context(seeded_db, {
            'session_id': session[0],
            'prompt': (1, 10),
        })
        update = _callback_update(f'ex:{exercise[0]}')
        captured = {}

        async def fake_show(update_obj, context_obj, text, markup=None):
            captured['text'] = text
            captured['markup'] = markup
            context_obj.user_data['prompt'] = (1, 10)

        monkeypatch.setattr('src.bot.show', fake_show)

        state = asyncio.run(choose_exercise(update, context))

        assert state == SET_WEIGHT
        assert 'Широчайшие' in captured['text']
        assert 'Вес' in captured['text']
        assert context.user_data['exercise_id'] == exercise[0]
        suggestion = context.user_data.get('suggestion') or {}
        assert suggestion.get('repetitions') == 10
        assert 'None' not in captured['text']

    def test_answer_network_blip_still_opens_card(self, seeded_db, allowed_user, monkeypatch):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        session = seeded_db.open_session()
        context = _make_context(seeded_db, {'session_id': session[0]})
        update = _callback_update(
            f'ex:{exercise[0]}',
            answer=AsyncMock(side_effect=NetworkError('httpx.ConnectError')),
        )
        opened = {'called': False}

        async def fake_open_measure(update_obj, context_obj, exercise_row):
            opened['called'] = True
            opened['exercise'] = exercise_row
            return SET_WEIGHT

        monkeypatch.setattr('src.bot.open_measure_prompt', fake_open_measure)

        state = asyncio.run(choose_exercise(update, context))

        assert state == SET_WEIGHT
        assert opened['called'] is True
        assert opened['exercise'][0] == exercise[0]
        update.callback_query.answer.assert_awaited()


class TestRepsAndSame:
    def test_negative_reps_keeps_rep_buttons(self, seeded_db, allowed_user, monkeypatch):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        session = seeded_db.open_session()
        context = _make_context(seeded_db, {
            'session_id': session[0],
            'prompt': (1, 10),
        })
        remember_exercise(context, exercise, session[0])
        context.user_data['draft_weight'] = 40.0
        context.user_data['suggestion'] = {'weight': 40.0, 'repetitions': 10, 'units': 'kg'}
        context.user_data['today_sets'] = []
        context.user_data['previous_last'] = None
        update = _text_update('-8')
        captured = {}

        async def fake_show(update_obj, context_obj, text, markup=None):
            captured['text'] = text
            captured['markup'] = markup

        monkeypatch.setattr('src.bot.show', fake_show)

        state = asyncio.run(receive_reps(update, context))

        assert state == SET_REPS
        assert 'больше нуля' in captured['text']
        flat = [button for row in captured['markup'].inline_keyboard for button in row]
        assert any(button.callback_data.startswith('r:') for button in flat)

    def test_same_goes_to_feeling(self, seeded_db, allowed_user, monkeypatch):
        exercise = seeded_db.get_exercise('Lat Pulldown')
        session = seeded_db.open_session()
        seeded_db.add_set(
            exercise[1],
            weight=40,
            repetitions=10,
            units='kg',
            feeling=3,
            session_id=session[0],
        )
        context = _make_context(seeded_db, {'session_id': session[0]})
        remember_exercise(context, exercise, session[0])
        update = _callback_update('same')
        captured = {}

        async def fake_show(update_obj, context_obj, text, markup=None):
            captured['text'] = text
            captured['markup'] = markup

        monkeypatch.setattr('src.bot.show', fake_show)

        state = asyncio.run(repeat_same(update, context))

        assert state == SET_FEELING
        assert context.user_data['draft_weight'] == 40.0
        assert context.user_data['draft_reps'] == 10
        assert 'Как прошло' in captured['text']
        assert 'могу ещё' in captured['text']
        flat = [button for row in captured['markup'].inline_keyboard for button in row]
        feel_buttons = [button for button in flat if button.callback_data.startswith('feel:')]
        assert {button.callback_data for button in feel_buttons} == {
            'feel:1', 'feel:2', 'feel:3', 'feel:4', 'feel:5',
        }
        assert all(any(ch.isdigit() for ch in button.text) for button in feel_buttons)
        assert any('😎' in button.text for button in feel_buttons)
