"""End-to-end: the real PTB Application with a faked network layer."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from telegram import Update
from telegram.ext import ExtBot

from bot import build_application
from database.database import Database
from handlers.common import open_db

OWNER = 42


class FakeBot(ExtBot):
    """Records every API call instead of talking to Telegram."""

    def __init__(self):
        super().__init__(token='1:fake')
        self._calls: list[tuple[str, dict]] = []

    async def _do_post(self, endpoint, data, *args, **kwargs):
        self._calls.append((endpoint, dict(data)))
        if endpoint == 'getMe':
            return {'id': 1, 'is_bot': True, 'first_name': 'gym', 'username': 'gym_bot'}
        if endpoint in ('sendMessage', 'editMessageText', 'sendDocument', 'sendPhoto'):
            return {'message_id': 100, 'date': 0, 'chat': {'id': 1, 'type': 'private'}, 'text': 'x'}
        return True

    def screens(self) -> list[str]:
        return [
            data['text'] for endpoint, data in self._calls
            if endpoint in ('sendMessage', 'editMessageText')
        ]

    def last_screen(self) -> str:
        return self.screens()[-1]

    def last_button_texts(self) -> list[str]:
        for endpoint, data in reversed(self._calls):
            if endpoint in ('sendMessage', 'editMessageText') and data.get('reply_markup'):
                return [b.text for row in data['reply_markup'].inline_keyboard for b in row]
        return []

    def last_buttons(self) -> list[str]:
        for endpoint, data in reversed(self._calls):
            if endpoint in ('sendMessage', 'editMessageText') and data.get('reply_markup'):
                return [b.callback_data for row in data['reply_markup'].inline_keyboard for b in row]
        return []


class Chat:
    """Feeds raw Telegram updates into an Application and returns the bot's replies."""

    def __init__(self, application, bot, user_id=OWNER):
        self.application, self.bot, self.user_id = application, bot, user_id
        self._next = 0

    def _user(self):
        return {'id': self.user_id, 'is_bot': False, 'first_name': 'me'}

    async def _send(self, payload):
        self._next += 1
        payload['update_id'] = self._next
        await self.application.process_update(Update.de_json(payload, self.bot))

    async def command(self, name):
        await self._send({'message': {
            'message_id': self._next + 1, 'date': 0, 'chat': {'id': 1, 'type': 'private'},
            'from': self._user(), 'text': f'/{name}',
            'entities': [{'type': 'bot_command', 'offset': 0, 'length': len(name) + 1}],
        }})

    async def text(self, value):
        await self._send({'message': {
            'message_id': self._next + 1, 'date': 0, 'chat': {'id': 1, 'type': 'private'},
            'from': self._user(), 'text': value,
        }})

    async def press(self, data):
        await self._send({'callback_query': {
            'id': str(self._next + 1), 'chat_instance': 'c', 'from': self._user(), 'data': data,
            'message': {
                'message_id': 100, 'date': 0, 'chat': {'id': 1, 'type': 'private'},
                'from': {'id': 1, 'is_bot': True, 'first_name': 'gym'}, 'text': 'x',
            },
        }})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', '1:fake')
    monkeypatch.setenv('TELEGRAM_ALLOWED_USER_ID', str(OWNER))
    monkeypatch.setenv('GYM_DB_PATH', str(tmp_path / 'gym.db'))
    monkeypatch.setenv('GYM_BACKUP_DIR', str(tmp_path / 'backups'))
    monkeypatch.setenv('GYM_STATE_PATH', str(tmp_path / 'state.pickle'))
    seed = Database(str(tmp_path / 'gym.db'))
    seed.add_exercise('Lat Pulldown', alias='Широчайшие', target_muscle_group='Спина')
    seed.set_body_weight(date.today(), 80.0)  # a fresh measurement: no weight question
    seed.close()
    return tmp_path


async def _boot():
    bot = FakeBot()
    application = build_application(bot=bot)
    await application.initialize()
    return application, bot, Chat(application, bot)


def _exercise_id(application) -> int:
    return open_db(application).get_exercise('Lat Pulldown').id


def test_a_whole_workout_through_the_real_handlers(env):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await chat.command('start')
            assert 'GymStatistics' in bot.last_screen()

            await chat.press('start_session')
            assert 'Выбери тренажёр' in bot.last_screen()

            await chat.press(f'ex:{_exercise_id(application)}')
            assert 'Вес' in bot.last_screen()
            await chat.text('42,5')                      # typed weight
            assert 'Повторения' in bot.last_screen()
            await chat.press('r:10')
            assert 'Как прошло' in bot.last_screen()
            await chat.press('feel:4')
            assert 'Подход записан' in bot.last_screen()

            await chat.press('same')                     # repeat quickly
            await chat.press('feel:5')
            assert '#2' in bot.last_screen()

            await chat.press('finish')
            assert 'закрыта' in bot.last_screen() and 'подходов: 2' in bot.last_screen()

            db = open_db(application)
            sets = db.get_all_workouts()
            assert [(row.weight, row.repetitions, row.feeling) for row in sets] == [(42.5, 10, 4), (42.5, 10, 5)]
            assert list((env / 'backups').glob('gym_*.db'))
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def test_strangers_never_reach_the_bot(env):
    async def scenario():
        application, bot, _owner = await _boot()
        stranger = Chat(application, bot, user_id=7)
        try:
            await stranger.command('start')
            await stranger.press('start_session')
            assert set(bot.screens()) == {'Доступ запрещён.'}
            assert open_db(application).get_all_sessions() == []
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def test_wizard_state_survives_a_restart(env):
    async def first_run():
        application, bot, chat = await _boot()
        try:
            await chat.command('start')
            await chat.press('start_session')
            await chat.press(f'ex:{_exercise_id(application)}')
            await chat.press('w:40')
            assert 'Повторения' in bot.last_screen()
        finally:
            await application.shutdown()

    async def second_run():
        application, bot, chat = await _boot()
        try:
            await chat.press('r:10')                     # button from the message of the previous run
            assert 'Как прошло' in bot.last_screen()
            await chat.press('feel:3')
            assert 'Подход записан' in bot.last_screen()
            assert len(open_db(application).get_all_workouts()) == 1
        finally:
            await application.shutdown()

    asyncio.run(first_run())
    asyncio.run(second_run())


def test_button_without_any_conversation_is_told_to_restart(env):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await chat.press('r:10')
            assert any(endpoint == 'answerCallbackQuery' and 'устарела' in data.get('text', '')
                       for endpoint, data in bot._calls)
            await chat.text('hello')
            assert any(endpoint == 'sendMessage' and '/start' in data['text'] for endpoint, data in bot._calls)
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def test_export_command_sends_a_document(env):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await chat.command('export')
            assert [endpoint for endpoint, _ in bot._calls].count('sendDocument') == 1
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def test_history_flow_lists_days_and_opens_a_set(env):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            db = open_db(application)
            session = db.open_session(date(2025, 3, 1))
            set_id = db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
            db.close_session(session.id)
            exercise_id = _exercise_id(application)

            await chat.command('start')
            await chat.press('hist')
            assert 'hd:2025-03-01' in bot.last_buttons()
            await chat.press('hd:2025-03-01')
            await chat.press(f'he:2025-03-01:{exercise_id}')
            assert '40 кг × 10' in bot.last_screen()
            await chat.press(f'hs:{set_id}')
            await chat.press('w:45')
            await chat.press('r:8')
            await chat.press('feel:2')
            assert '45 кг × 8' in bot.last_screen()
            assert db.get_set(set_id).weight == 45.0
        finally:
            await application.shutdown()

    asyncio.run(scenario())
