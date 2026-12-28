"""Start menu at the bottom, history adds, barbell plates, bike stages, rest timer."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import date

from app_e2e_test import _boot, env  # noqa: F401  (fixture)
from bot_choices import parse_rpm
from database.database import Database
from database.migrations import BAR_CURL
from handlers.common import open_db
from plates import format_total, to_plate, to_total
from rest_timer import DEFAULT_SECONDS, cycle_rest, rest_seconds, stop_rest
from stats import MODE_BIKE, format_set_line, summarize_days


def _scenario(env, body):
    async def run():
        application, bot, chat = await _boot()
        try:
            await body(application, bot, chat)
        finally:
            await application.shutdown()

    asyncio.run(run())


def test_start_puts_a_new_menu_at_the_bottom(env):
    async def body(application, bot, chat):
        await chat.command('start')
        first = sum(1 for endpoint, _ in bot._calls if endpoint == 'sendMessage')
        await chat.command('start')
        second = sum(1 for endpoint, _ in bot._calls if endpoint == 'sendMessage')
        assert second == first + 1
        assert any(endpoint == 'deleteMessage' for endpoint, _ in bot._calls)

    _scenario(env, body)


def test_a_past_day_accepts_another_set(env):
    async def body(application, bot, chat):
        db = open_db(application)
        session = db.open_session(date(2025, 3, 1))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)
        exercise_id = db.get_exercise('Lat Pulldown').id

        await chat.command('start')
        await chat.press('hist')
        await chat.press('hd:2025-03-01')
        await chat.press(f'he:2025-03-01:{exercise_id}')
        assert f'hadd:2025-03-01:{exercise_id}' in bot.last_buttons()
        await chat.press(f'hadd:2025-03-01:{exercise_id}')
        await chat.press('w:42.5')
        await chat.press('r:8')
        await chat.press('feel:4')
        assert '42.5 кг × 8' in bot.last_screen()
        sets = db.get_sets_for_exercise('Lat Pulldown', workout_date=date(2025, 3, 1))
        assert [(row.weight, row.repetitions) for row in sets] == [(40, 10), (42.5, 8)]
        assert all(row.created_at is None for row in sets)

    _scenario(env, body)


def test_cardio_group_asks_how_the_stage_is_logged(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('machines')
        await chat.press('mxnew')
        await chat.text('Bike')
        await chat.press('newskip')
        from catalog import MUSCLE_GROUPS
        index = list(MUSCLE_GROUPS).index('Кардио')
        await chat.press(f'grp:{index}')
        assert 'type:bike' in bot.last_buttons()
        assert 'type:strength' not in bot.last_buttons()
        await chat.press('type:bike')
        created = open_db(application).get_exercise('Bike')
        assert created.type == 'cardio' and created.cardio_kind == 'bike'

    _scenario(env, body)


def test_barbell_history_becomes_the_whole_bar(tmp_path):
    path = tmp_path / 'bar.db'
    db = Database(str(path))
    db.add_exercise(BAR_CURL, alias='Хабибцепц', target_muscle_group='Бицепс')
    session = db.open_session(date(2025, 1, 1))
    db.add_set(BAR_CURL, weight=2.5, repetitions=10, feeling=3, session_id=session.id)
    db.add_set(BAR_CURL, weight=3.75, repetitions=10, feeling=4, session_id=session.id)
    db.close_session(session.id)
    db._connection.execute('UPDATE Exercises SET bar_weight = NULL, weight_step = 2.5;')
    db._connection.execute('PRAGMA user_version = 3;')
    db.commit()
    db.close()

    upgraded = Database(str(path))
    try:
        curl = upgraded.get_exercise(BAR_CURL)
        assert curl.bar_weight == 7.5 and curl.weight_step == 1.25
        weights = [row.weight for row in upgraded.get_sets_for_exercise(BAR_CURL, workout_date=date(2025, 1, 1))]
        assert weights == [12.5, 15.0]
    finally:
        upgraded.close()

    again = Database(str(path))
    try:
        weights = [row.weight for row in again.get_sets_for_exercise(BAR_CURL, workout_date=date(2025, 1, 1))]
        assert weights == [12.5, 15.0]
    finally:
        again.close()


def test_plate_math_and_the_logged_line():
    assert to_total(2.5, 7.5) == 12.5
    assert to_plate(15, 7.5) == 3.75
    assert format_total(12.5, 7.5) == '12.5 кг (2 × 2.5 + гриф 7.5)'
    line = format_set_line({'weight': 12.5, 'repetitions': 10, 'units': 'kg', 'feeling': 3}, bar=7.5)
    assert line.startswith('12.5 кг (2 × 2.5 + гриф 7.5)')


def test_bike_stage_is_saved_with_resistance_and_rpm(env):
    async def body(application, bot, chat):
        db = open_db(application)
        db.add_exercise(
            'Stationary Bike', alias='Велотренажер', target_muscle_group='Кардио',
            exercise_type='cardio', cardio_kind='bike',
        )
        bike = db.get_exercise('Stationary Bike').id
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{bike}')
        await chat.text('3')
        assert 'Сопротивление' in bot.last_screen()
        await chat.text('4')
        assert 'Обороты' in bot.last_screen()
        await chat.text('60-65')
        await chat.press('feel:3')
        row = db.get_all_workouts()[0]
        assert (row.time, row.level, row.rpm_min, row.rpm_max, row.speed) == (180, 4, 60, 65, None)
        assert 'сопр. 4' in bot.last_screen()
        await chat.press('bikedist')
        await chat.text('4.67')
        session = db.get_open_session()
        assert db.schedule_distance(session.id, bike) == 4.67

    _scenario(env, body)


def test_rpm_parser_and_bike_summary():
    assert parse_rpm('62') == (62, 62)
    assert parse_rpm('60-65') == (60, 65)
    assert parse_rpm('70–75') == (70, 75)
    assert parse_rpm('abc') is None
    stats = summarize_days([
        ('2026-12-28', [
            {'time': 180, 'level': 4, 'feeling': 3},
            {'time': 90, 'level': 6, 'feeling': 4},
        ]),
    ], mode=MODE_BIKE, distance_of=lambda day: 4.67)
    assert stats[0].distance == 4.67
    assert stats[0].value == round((180 * 4 + 90 * 6) / 270, 2)


def test_rest_choice_cycles_and_can_be_switched_off():
    context = type('C', (), {'user_data': {}, 'application': type('A', (), {'bot_data': {}})()})()
    assert rest_seconds(context) == DEFAULT_SECONDS
    cycle_rest(context)
    assert rest_seconds(context) == 120
    stop_rest(context)
    assert rest_seconds(context) is None


def test_a_bare_history_weight_means_three_sets():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    from rebuild_history import parse_exercise_line

    bare = parse_exercise_line('Ноги снизу вверх — 40; 2/5')
    assert [item['weight'] for item in bare['sets']] == [40, 40, 40]
    two = parse_exercise_line('Дельта — 37.5; оценки 4,4/5')
    assert len(two['sets']) == 2
    arrow = parse_exercise_line('Спина — 30->35 (1,2); 2/5')
    assert [item['weight'] for item in arrow['sets']] == [30, 35, 35]


def test_the_menu_says_workouts_and_opens_progress_from_the_machine(env):
    async def body(application, bot, chat):
        await chat.command('start')
        labels = bot.last_button_texts()
        assert '📋 Тренировки' in labels
        assert '📈 Прогресс' not in labels
        await chat.press('hist')
        assert 'Тренировки' in bot.last_screen() or 'Тренировок пока нет' in bot.last_screen()

        machine = open_db(application).get_exercise('Lat Pulldown').id
        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mx:{machine}')
        assert f'mxprog:{machine}' in bot.last_buttons()
        before = sum(1 for endpoint, _ in bot._calls if endpoint == 'sendMessage')
        await chat.press(f'mxprog:{machine}')
        captions = [data.get('caption') or data.get('text') or '' for endpoint, data in bot._calls
                    if endpoint in ('sendPhoto', 'sendMessage')]
        assert any('Lat Pulldown' in text and 'тренировок:' in text for text in captions)
        assert 'Lat Pulldown' in bot.last_screen() and 'Группа:' in bot.last_screen()
        assert any(endpoint == 'editMessageReplyMarkup' for endpoint, _ in bot._calls)
        assert sum(1 for endpoint, _ in bot._calls if endpoint == 'sendMessage') > before

    _scenario(env, body)


def test_history_add_button_says_stage_for_cardio(env):
    async def body(application, bot, chat):
        db = open_db(application)
        db.add_exercise('Treadmill', alias='Дорожка', exercise_type='cardio', target_muscle_group='Кардио')
        session = db.open_session(date(2025, 3, 1))
        db.add_set('Treadmill', time=180, speed=6, feeling=3, session_id=session.id)
        db.close_session(session.id)
        exercise_id = db.get_exercise('Treadmill').id

        await chat.command('start')
        await chat.press('hist')
        await chat.press('hd:2025-03-01')
        await chat.press(f'he:2025-03-01:{exercise_id}')
        assert '➕ Добавить этап' in bot.last_button_texts()
        assert '➕ Добавить подход' not in bot.last_button_texts()

    _scenario(env, body)


def test_fill_adds_the_two_missing_history_sets(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    from fill_history_sets import fill

    path = tmp_path / 'gym.db'
    db = Database(str(path))
    db.add_exercise('Wide Grip Lat Pulldown', alias='Спина')
    db.add_exercise('Wide Pull Up', alias='Подтягивания', weight_type='assisted')
    session = db.open_session(date(2025, 3, 11))
    db.add_set('Wide Grip Lat Pulldown', weight=30, repetitions=10, session_id=session.id)
    db.add_set('Wide Pull Up', weight=14, repetitions=9, feeling=4, session_id=session.id)
    db.close_session(session.id)
    db.close()

    assert fill(str(path)) == 1
    db = Database(str(path))
    assert [row.weight for row in db.get_sets_for_exercise('Wide Grip Lat Pulldown', workout_date=date(2025, 3, 11))] == [30, 30, 30]
    assert len(db.get_sets_for_exercise('Wide Pull Up', workout_date=date(2025, 3, 11))) == 1
    db.close()
    assert fill(str(path)) == 0


def test_fresh_database_is_version_4(tmp_path):
    db = Database(str(tmp_path / 'fresh.db'))
    try:
        assert db._connection.execute('PRAGMA user_version;').fetchone()[0] == 4
        columns = [row[1] for row in db._connection.execute('PRAGMA table_info(Workouts);')]
        assert 'level' in columns
    finally:
        db.close()


def test_old_workouts_check_is_rebuilt(tmp_path):
    """A v3 file still rejects a bike stage until the table is copied."""
    path = tmp_path / 'v3.db'
    Database(str(path)).close()
    connection = sqlite3.connect(path)
    connection.execute('PRAGMA user_version = 3;')
    connection.commit()
    connection.close()
    db = Database(str(path))
    try:
        db.add_exercise('Stationary Bike', exercise_type='cardio', cardio_kind='bike')
        session = db.open_session(date(2026, 12, 28))
        db.add_set('Stationary Bike', time=180, level=4, rpm_min=60, rpm_max=65, feeling=3, session_id=session.id)
        assert db.get_all_workouts()[0].level == 4
    finally:
        db.close()
