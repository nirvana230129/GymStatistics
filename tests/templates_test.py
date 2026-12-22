"""Workout templates: storage, rotation, the start-of-workout choice and the management screens."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

from app_e2e_test import _boot, env  # noqa: F401  (env is a fixture)
from backup import export_json
from database.database import Database
from handlers.common import open_db


# --- database ---

@pytest.fixture
def machines(db):
    for name in ('Squat', 'Leg Press', 'Curl', 'Row'):
        db.add_exercise(name)
    return {name: db.get_exercise(name).id for name in ('Squat', 'Leg Press', 'Curl', 'Row')}


def test_template_items_keep_their_order_and_can_be_moved(db, machines):
    template_id = db.create_template('Ноги', [machines['Squat'], machines['Leg Press']])
    db.add_template_item(template_id, machines['Curl'])
    db.add_template_item(template_id, machines['Curl'])  # a repeat changes nothing
    assert [item.name for item in db.template_exercises(template_id)] == ['Squat', 'Leg Press', 'Curl']

    db.move_template_item(template_id, machines['Curl'], -1)
    db.move_template_item(template_id, machines['Squat'], -1)  # already first: no-op
    assert [item.name for item in db.template_exercises(template_id)] == ['Squat', 'Curl', 'Leg Press']

    db.remove_template_item(template_id, machines['Squat'])
    assert [item.name for item in db.template_exercises(template_id)] == ['Curl', 'Leg Press']


def test_template_names_are_unique_and_not_empty(db):
    db.create_template('Ноги')
    with pytest.raises(ValueError):
        db.create_template('Ноги')
    with pytest.raises(ValueError):
        db.create_template('  ')
    other = db.create_template('Верх')
    with pytest.raises(ValueError):
        db.rename_template(other, 'Ноги')


def test_deleting_a_machine_or_a_template_cleans_up(db, machines):
    template_id = db.create_template('Ноги', [machines['Squat'], machines['Curl']])
    session = db.open_session(date(2026, 12, 1))
    db.set_session_template(session.id, template_id)

    db.delete_exercise('Curl')
    assert [item.name for item in db.template_exercises(template_id)] == ['Squat']

    db.delete_template(template_id)
    assert db.templates() == []
    assert db.session_template_id(session.id) is None


def test_the_rotation_follows_the_last_used_template(db, machines):
    legs = db.create_template('Ноги', [machines['Squat']])
    upper = db.create_template('Верх', [machines['Row']])
    pull = db.create_template('Тяга', [machines['Curl']])
    assert db.next_template().id == legs  # nothing used yet

    def workout(day, template_id, exercise):
        session = db.open_session(day)
        db.set_session_template(session.id, template_id)
        db.add_set(exercise, weight=10, repetitions=5, session_id=session.id)
        db.close_session(session.id)

    workout(date(2026, 12, 1), legs, 'Squat')
    assert db.next_template().id == upper
    workout(date(2026, 12, 3), upper, 'Row')
    workout(date(2026, 12, 5), pull, 'Curl')
    assert db.next_template().id == legs  # wraps around

    db.open_session(date(2026, 12, 8))  # an empty session with no sets is not a workout
    assert db.next_template().id == legs

    db.move_template(legs, 1)  # rotation order: Верх, Ноги, Тяга
    assert [item.name for item in db.templates()] == ['Верх', 'Ноги', 'Тяга']
    assert db.next_template().name == 'Верх'


def test_session_exercise_ids_are_in_workout_order(db, machines):
    session = db.open_session(date(2026, 12, 1))
    for name in ('Curl', 'Squat', 'Row'):
        db.add_set(name, weight=5, repetitions=5, session_id=session.id)
    assert db.session_exercise_ids(session.id) == [machines['Curl'], machines['Squat'], machines['Row']]


def test_export_lists_the_templates(db, machines):
    db.create_template('Ноги', [machines['Squat'], machines['Leg Press']])
    assert export_json(db)['templates'] == [{'name': 'Ноги', 'exercises': ['Squat', 'Leg Press']}]


def test_an_existing_database_gets_a_starter_template(tmp_path):
    path = str(tmp_path / 'old.db')
    first = Database(path)
    for name in ('A', 'B', 'C'):
        first.add_exercise(name)
    session = first.open_session(date(2026, 12, 1))
    for name in ('B', 'A'):
        first.add_set(name, weight=5, repetitions=5, session_id=session.id)
    first.add_exercise('Unused')
    first._connection.execute('PRAGMA user_version = 2;')
    first.close()

    upgraded = Database(path)
    try:
        (template,) = upgraded.templates()
        assert template.name == 'Полная тренировка'
        assert [item.name for item in upgraded.template_exercises(template.id)] == ['B', 'A']
    finally:
        upgraded.close()


# --- the bot ---

def _scenario(body):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await body(application, bot, chat)
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def _setup(application, templates=2):
    db = open_db(application)
    for name in ('Squat', 'Leg Press', 'Curl', 'Row'):
        db.add_exercise(name, target_muscle_group='Спина')
    ids = {name: db.get_exercise(name).id for name in ('Squat', 'Leg Press', 'Curl', 'Row')}
    legs = db.create_template('Ноги', [ids['Leg Press'], ids['Squat']])
    if templates > 1:
        db.create_template('Верх', [ids['Row'], ids['Curl']])
    return db, ids, legs


def _buttons(bot):
    return bot.last_button_texts()


def test_the_start_screen_offers_the_next_day_on_top(env):
    async def body(application, bot, chat):
        db, ids, legs = _setup(application)
        earlier = db.open_session(date.today() - timedelta(days=3))
        db.set_session_template(earlier.id, legs)
        db.add_set('Squat', weight=60, repetitions=8, session_id=earlier.id)
        db.close_session(earlier.id)

        await chat.command('start')
        await chat.press('start_session')
        assert 'Какой день' in bot.last_screen() and 'Прошлый раз: <b>Ноги</b>' in bot.last_screen()
        assert _buttons(bot)[0] == '▶️ Верх — по кругу'
        assert 'Ноги · 2 упр.' in _buttons(bot) and 'Без шаблона' in _buttons(bot)

        await chat.press(f'tpc:{db.templates()[1].id}')
        screen, buttons = bot.last_screen(), _buttons(bot)
        assert 'Верх' in screen
        listed = [text for text in buttons if text in ('Row', 'Curl', 'Squat', 'Leg Press', 'Lat Pulldown')]
        assert listed == ['Row', 'Curl']  # only the template, in its order
        assert buttons[0] == '▶️ По плану: Row'
        assert '➕ Другие тренажёры' in buttons

        await chat.press('tplmore')
        buttons = _buttons(bot)
        assert buttons[buttons.index('Row') + 1] == 'Curl' and 'Squat' in buttons
        assert '📋 Только шаблон' in buttons

    _scenario(body)


def test_machines_done_outside_the_template_stay_visible(env):
    async def body(application, bot, chat):
        db, ids, _legs = _setup(application)
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'tpc:{db.templates()[0].id}')
        await chat.press(f"ex:{ids['Curl']}")  # not in «Ноги»
        await chat.press('w:10')
        await chat.press('r:10')
        await chat.press('feel:3')
        await chat.press('next_exercise')
        assert '✅ Curl · 1' in _buttons(bot)

    _scenario(body)


def test_a_single_template_is_applied_without_asking(env):
    async def body(application, bot, chat):
        db, _ids, legs = _setup(application, templates=1)
        await chat.command('start')
        await chat.press('start_session')
        assert 'Какой день' not in bot.last_screen() and 'Ноги' in bot.last_screen()
        assert db.session_template_id(db.get_open_session().id) == legs

    _scenario(body)


def test_free_workout_and_back_from_the_choice(env):
    async def body(application, bot, chat):
        db, _ids, _legs = _setup(application)
        await chat.command('start')
        await chat.press('start_session')
        await chat.press('tpcback')
        assert db.get_open_session() is None  # the empty session is gone
        assert 'GymStatistics' in bot.last_screen()

        await chat.press('start_session')
        await chat.press('tpc:none')
        assert db.session_template_id(db.get_open_session().id) is None
        assert '➕ Другие тренажёры' not in _buttons(bot)

    _scenario(body)


def test_create_a_template_by_hand(env):
    async def body(application, bot, chat):
        db = open_db(application)
        for name in ('Squat', 'Curl'):
            db.add_exercise(name, target_muscle_group='Спина')
        ids = {name: db.get_exercise(name).id for name in ('Squat', 'Curl')}

        await chat.command('start')
        await chat.press('machines')
        await chat.press('mxtpl')
        assert 'Шаблонов пока нет' in bot.last_screen()
        await chat.press('tmnew')
        assert '✖️ Отмена' in _buttons(bot)
        await chat.text('Ноги')
        assert 'Добавить в «Ноги»' in bot.last_screen()
        await chat.press(f"tma:{ids['Curl']}")
        await chat.press(f"tma:{ids['Squat']}")
        await chat.press(f"tm:{db.templates()[0].id}")
        assert [item.name for item in db.template_exercises(db.templates()[0].id)] == ['Curl', 'Squat']
        assert '1. Curl' in bot.last_screen() and '2. Squat' in bot.last_screen()

        await chat.press(f"tmiu:{db.templates()[0].id}:{ids['Squat']}")
        assert [item.name for item in db.template_exercises(db.templates()[0].id)] == ['Squat', 'Curl']

        await chat.press(f"tmren:{db.templates()[0].id}")
        await chat.text('Ноги и кор')
        assert db.templates()[0].name == 'Ноги и кор'

        await chat.press(f"tmdel:{db.templates()[0].id}")
        assert 'Удалить шаблон' in bot.last_screen()
        await chat.press(f"tmdelok:{db.templates()[0].id}")
        assert db.templates() == []

    _scenario(body)


def test_name_input_has_an_exit_and_rejects_duplicates(env):
    async def body(application, bot, chat):
        db, _ids, _legs = _setup(application, templates=1)
        await chat.command('start')
        await chat.press('machines')
        await chat.press('mxtpl')
        await chat.press('tmnew')
        await chat.text('Ноги')
        assert 'уже есть' in bot.last_screen()
        await chat.press('tmcancel')
        assert 'Шаблоны тренировок' in bot.last_screen() and len(db.templates()) == 1

    _scenario(body)


def test_save_a_finished_workout_as_a_template(env):
    async def body(application, bot, chat):
        db = open_db(application)
        db.add_exercise('Curl')
        await chat.command('start')
        await chat.press('start_session')
        for name_id in (db.get_exercise('Curl').id, db.get_exercise('Lat Pulldown').id):
            await chat.press(f'ex:{name_id}')
            await chat.press('w:20')
            await chat.press('r:10')
            await chat.press('feel:3')
            await chat.press('next_exercise')
        await chat.press('finish')
        assert '💾 Сохранить как шаблон' in _buttons(bot)

        session = db.get_all_sessions()[-1]
        await chat.press(f'savetpl:{session.id}')
        await chat.text('Мой день')
        template = db.templates()[0]
        assert template.name == 'Мой день'
        assert [item.name for item in db.template_exercises(template.id)] == ['Curl', 'Lat Pulldown']

    _scenario(body)


def test_history_day_can_be_saved_as_a_template(env):
    async def body(application, bot, chat):
        db = open_db(application)
        earlier = db.open_session(date.today() - timedelta(days=2))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, session_id=earlier.id)
        db.close_session(earlier.id)
        await chat.command('start')
        await chat.press('hist')
        await chat.press(f'hd:{earlier.date}')
        assert '💾 Как шаблон' in _buttons(bot)
        await chat.press(f'savetpl:{earlier.id}')
        await chat.press('tmcancel')  # back to the day, nothing created
        assert earlier.date in bot.last_screen() and db.templates() == []

    _scenario(body)
