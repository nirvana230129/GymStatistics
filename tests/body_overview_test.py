"""Body weight, the real load of assisted lifts, attendance statistics and the weight prompt reason."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

from app_e2e_test import _boot, _exercise_id, env  # noqa: F401  (env is a fixture)
from charts import render_overview, render_strength_chart
from handlers.common import open_db
from stats import (
    MODE_ASSISTED,
    attendance_summary,
    body_lookup,
    format_body_weight,
    summarize_days,
    weekly_counts,
)

TODAY = date(2026, 12, 19)  # a Saturday


# --- database ---

def test_body_weights_are_stored_per_day_and_overwritten(db):
    db.set_body_weight(date(2026, 12, 1), 82)
    db.set_body_weight(date(2026, 12, 8), 81.5)
    db.set_body_weight(date(2026, 12, 8), 81.0)
    assert db.body_weights() == [(date(2026, 12, 1), 82.0), (date(2026, 12, 8), 81.0)]
    assert db.last_body_weight() == (date(2026, 12, 8), 81.0)
    with pytest.raises(ValueError):
        db.set_body_weight(date(2026, 12, 9), 0)


def test_workout_days_ignore_empty_sessions(db):
    db.add_exercise('A')
    done = db.open_session(date(2026, 12, 1))
    db.add_set('A', weight=10, repetitions=5, session_id=done.id)
    db.close_session(done.id)
    db.open_session(date(2026, 12, 5))  # opened, nothing logged
    assert db.workout_days() == [date(2026, 12, 1)]


def test_export_contains_body_weights(db):
    from backup import export_json

    db.set_body_weight(date(2026, 12, 1), 82)
    assert export_json(db)['body_weights'] == [{'date': '2026-12-01', 'kg': 82.0}]


# --- statistics ---

def test_body_lookup_uses_the_nearest_earlier_measurement():
    lookup = body_lookup([(date(2026, 1, 10), 80.0), (date(2026, 2, 10), 78.0)])
    assert lookup(date(2026, 1, 20)) == 80.0
    assert lookup(date(2026, 2, 10)) == 78.0
    assert lookup(date(2026, 1, 1)) == 80.0  # before the first one: the first one
    assert body_lookup([])(date(2026, 1, 1)) is None


def test_assisted_days_get_the_real_load():
    days = [
        ('2026-01-12', [{'weight': 14.0, 'repetitions': 8, 'feeling': 3}]),
        ('2026-02-12', [{'weight': 7.0, 'repetitions': 6, 'feeling': 3}]),
    ]
    lookup = body_lookup([(date(2026, 1, 10), 80.0), (date(2026, 2, 10), 78.0)])
    stats = summarize_days(days, mode=MODE_ASSISTED, body_of=lookup)
    assert [(item.body, item.load) for item in stats] == [(80.0, 66.0), (78.0, 71.0)]
    assert summarize_days(days, mode=MODE_ASSISTED)[0].load is None


def test_weekly_counts_and_attendance():
    visits = [date(2026, 12, 1), date(2026, 12, 4), date(2026, 12, 8), date(2026, 12, 14), date(2026, 12, 17)]
    assert [count for _week, count in weekly_counts(visits, TODAY, weeks=4)] == [0, 2, 1, 2]
    summary = attendance_summary(visits, TODAY)
    assert summary['total'] == 5 and summary['this_month'] == 5 and summary['this_week'] == 2
    assert summary['streak_weeks'] == 3
    assert summary['longest_break'] == 6
    assert attendance_summary([], TODAY)['total'] == 0


def test_an_unfinished_week_does_not_break_the_streak():
    visits = [date(2026, 12, 8), date(2026, 12, 14)]
    monday = date(2026, 12, 21)  # nothing yet this week
    assert attendance_summary(visits, monday)['streak_weeks'] == 2
    assert attendance_summary(visits, date(2026, 12, 28))['streak_weeks'] == 0


def test_format_body_weight_shows_the_monthly_change():
    entries = [(date(2026, 11, 10), 83.0), (date(2026, 12, 12), 81.5)]
    text = format_body_weight(entries, TODAY)
    assert '81.5 кг' in text and '−1.5' in text
    assert format_body_weight([], TODAY) == ''


def test_charts_render_with_load_and_overview():
    days = [(f'2026-0{month}-10', [{'weight': 14.0 - month, 'repetitions': 8, 'feeling': 3}]) for month in range(1, 5)]
    lookup = body_lookup([(date(2026, 1, 1), 80.0)])
    stats = summarize_days(days, mode=MODE_ASSISTED, body_of=lookup)
    assert render_strength_chart('Pull', stats, mode=MODE_ASSISTED)[:4] == b'\x89PNG'
    weekly = weekly_counts([date(2026, 12, 1)], TODAY)
    assert render_overview(weekly, [])[:4] == b'\x89PNG'
    assert render_overview(weekly, [(date(2026, 11, 1), 80.0), (date(2026, 12, 1), 79.0)])[:4] == b'\x89PNG'


# --- the bot ---

def _scenario(body):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await body(application, bot, chat)
        finally:
            await application.shutdown()

    asyncio.run(scenario())


def _make_stale(application):
    db = open_db(application)
    db.delete_body_weight(date.today())
    db.set_body_weight(date.today() - timedelta(days=9), 82.0)
    return db


def test_a_stale_body_weight_is_asked_before_the_workout(env):
    async def body(application, bot, chat):
        db = _make_stale(application)
        await chat.command('start')
        await chat.press('start_session')
        assert 'Вес тела' in bot.last_screen() and '82' in bot.last_screen()
        assert '⏭ Пропустить' in bot.last_button_texts()

        await chat.text('abc')
        assert 'Нужно число' in bot.last_screen()
        await chat.text('81,5')
        assert db.last_body_weight() == (date.today(), 81.5)
        assert 'Выбери тренажёр' in bot.last_screen() and '81.5' in bot.last_screen()

    _scenario(body)


def test_skipping_the_question_does_not_repeat_it_today(env):
    async def body(application, bot, chat):
        _make_stale(application)
        await chat.command('start')
        await chat.press('start_session')
        await chat.press('bwskip')
        assert 'Выбери тренажёр' in bot.last_screen()
        await chat.command('start')
        await chat.press('resume')
        assert 'Вес тела' not in bot.last_screen()

    _scenario(body)


def test_body_weight_from_the_menu_and_the_quick_buttons(env):
    async def body(application, bot, chat):
        db = _make_stale(application)
        await chat.command('start')
        await chat.press('bodyweight')
        assert '✅ 82 — как в прошлый раз' in bot.last_button_texts()[0]
        assert '⬅️ Назад' in bot.last_button_texts()
        await chat.press('bw:81.5')
        assert db.last_body_weight() == (date.today(), 81.5)
        assert 'GymStatistics' in bot.last_screen()

    _scenario(body)


def test_statistics_screen_sends_a_chart_and_keeps_the_menu(env):
    async def body(application, bot, chat):
        db = open_db(application)
        earlier = db.open_session(date.today() - timedelta(days=3))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=earlier.id)
        db.close_session(earlier.id)
        await chat.command('start')
        await chat.press('overview')
        photos = [data for endpoint, data in bot._calls if endpoint == 'sendPhoto']
        assert photos and 'Статистика' in photos[-1]['caption'] and 'Вес тела' in photos[-1]['caption']
        assert 'GymStatistics' in bot.last_screen()

    _scenario(body)


def test_the_weight_prompt_explains_where_the_plan_comes_from(env):
    async def body(application, bot, chat):
        db = open_db(application)
        earlier = db.open_session(date.today() - timedelta(days=7))
        for feeling in (5, 4, 2):  # one tired last set must not lower the weight
            db.add_set('Lat Pulldown', weight=22.5, repetitions=10, feeling=feeling, session_id=earlier.id)
        db.close_session(earlier.id)

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        assert '✅ 22.5 — по плану' in bot.last_button_texts()[0]
        assert '💡' in bot.last_screen() and '5·4·2' in bot.last_screen()

    _scenario(body)


def test_an_easy_set_raises_the_next_one_inside_the_workout(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('w:40')
        await chat.press('r:10')
        await chat.press('feel:5')
        await chat.press('another_set')
        assert '✅ 42.5 — по плану' in bot.last_button_texts()[0]
        assert 'лёгким' in bot.last_screen()

    _scenario(body)
