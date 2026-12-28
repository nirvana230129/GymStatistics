"""End-to-end scenarios for the second round of features (dates, machines, cardio, ...)."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from app_e2e_test import OWNER, _boot, _exercise_id, env  # noqa: F401  (env is a fixture)
from handlers.common import open_db


def run(coro):
    return asyncio.run(coro)


def _scenario(env, body):
    async def scenario():
        application, bot, chat = await _boot()
        try:
            await body(application, bot, chat)
        finally:
            await application.shutdown()

    run(scenario())


def _user_data(application) -> dict:
    return application.user_data[OWNER]


def _yesterday() -> date:
    return date.today() - timedelta(days=1)


def _add_machine(db, name, **kwargs):
    db.add_exercise(name, **kwargs)
    return db.get_exercise(name).id


# --- menu ---

def test_start_has_no_feeling_legend_and_shows_the_last_workout(env):
    async def body(application, bot, chat):
        db = open_db(application)
        session = db.open_session(date.today() - timedelta(days=3))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)

        await chat.command('start')
        text = bot.last_screen()
        assert 'как прошло' not in text.lower() and 'запас около одного' not in text
        assert 'Последняя' in text and '3 дня назад' in text
        assert 'resume' not in bot.last_buttons() and 'pick_date' in bot.last_buttons()

    _scenario(env, body)


def test_start_registers_the_command_list(env):
    async def body(application, bot, chat):
        await application.post_init(application)
        commands = [data for endpoint, data in bot._calls if endpoint == 'setMyCommands']
        assert commands and 'cancel' in str(commands[-1]['commands'])

    _scenario(env, body)


# --- leaving input screens ---

def test_settings_name_prompt_has_an_exit_and_cancel_clears_the_state(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('settings')
        await chat.press('cfgadd')
        assert 'cfgback' in bot.last_buttons()           # an exit button exists

        await chat.press('cfgback')
        assert 'Настройки' in bot.last_screen()

        await chat.press('cfgadd')
        await chat.text('седло')
        assert _user_data(application)['setting_name'] == 'седло'
        await chat.command('cancel')
        assert 'Отменено' in bot.last_screen()
        assert 'setting_name' not in _user_data(application)
        assert open_db(application).get_exercise('Lat Pulldown').machine_settings is None

    _scenario(env, body)


def test_cancel_drops_a_half_entered_set_and_new_machine_wizard(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('start_session')
        await chat.press('new_exercise')
        await chat.text('Leg Press')
        assert _user_data(application)['new_exercise'] == {'name': 'Leg Press'}
        await chat.command('cancel')
        assert 'new_exercise' not in _user_data(application)
        assert 'GymStatistics' in bot.last_screen()

        await chat.press('resume')
        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('w:40')
        await chat.command('cancel')
        assert _user_data(application)['draft'] == {}

    _scenario(env, body)


def test_every_text_prompt_of_the_wizard_has_a_cancel_button(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('start_session')
        await chat.press('new_exercise')
        assert 'newcancel' in bot.last_buttons()
        await chat.text('Leg Press')
        assert 'newcancel' in bot.last_buttons() and 'newskip' in bot.last_buttons()
        await chat.press('newskip')
        assert 'newcancel' in bot.last_buttons()
        await chat.press('grp:0')
        await chat.press('wtype:normal')
        assert 'newcancel' in bot.last_buttons()
        assert 'step:2.5' in bot.last_buttons()
        await chat.press('step:5')
        assert open_db(application).get_exercise('Leg Press').weight_step == 5.0

    _scenario(env, body)


# --- feeling scale ---

def test_the_feeling_scale_is_shown_only_on_request(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('w:40')
        await chat.press('r:10')
        assert 'запас около одного' not in bot.last_screen()
        await chat.press('legend')
        assert 'запас около одного' in bot.last_screen() and 'legend' in bot.last_buttons()
        await chat.press('legend')
        assert 'запас около одного' not in bot.last_screen()

    _scenario(env, body)


# --- recommended value as a button ---

def test_plan_button_replaces_the_hint_text(env):
    async def body(application, bot, chat):
        db = open_db(application)
        earlier = db.open_session(date.today() - timedelta(days=7))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=4, session_id=earlier.id)
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=5, session_id=earlier.id)
        db.close_session(earlier.id)

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        text = bot.last_screen()
        assert 'Кнопка или число' not in text and 'Середина' not in text
        assert '✅ 42.5 — по плану' in bot.last_button_texts()[0]
        assert bot.last_button_texts()[1:5] == ['37.5', '40', '45', '47.5']

        await chat.text('abc')
        assert 'Нужно число' in bot.last_screen()        # the hint appears only after a mistake

        await chat.press('w:42.5')
        assert '✅ 10 — по плану' in bot.last_button_texts()[0]

    _scenario(env, body)


# --- workout dates ---

def test_backdated_workout_has_no_timing_and_is_marked(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('pick_date')
        assert f'dp:{_yesterday().isoformat()}' in bot.last_buttons()
        await chat.press(f'dp:{_yesterday().isoformat()}')
        assert 'задним числом' in bot.last_screen()

        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('w:40')
        await chat.press('r:10')
        await chat.press('feel:3')
        await chat.press('another_set')
        assert 'Отдых' not in bot.last_screen()
        await chat.press('w:40')
        await chat.press('r:10')
        await chat.press('feel:3')
        await chat.press('finish')

        db = open_db(application)
        assert db.get_session_by_date(_yesterday()) is not None
        assert db.get_session_by_date(date.today()) is None
        assert all(row.created_at is None for row in db.get_all_workouts())
        assert 'время:' not in bot.last_screen()

    _scenario(env, body)


def test_typed_date_future_and_garbage_are_refused(env):
    async def body(application, bot, chat):
        await chat.command('start')
        await chat.press('pick_date')
        await chat.text('вчера')
        assert 'Не понял' in bot.last_screen()
        future = date.today() + timedelta(days=2)
        await chat.text(future.strftime('%d.%m.%Y'))
        assert 'ещё не наступила' in bot.last_screen()
        assert open_db(application).get_all_sessions() == []

        await chat.text(_yesterday().strftime('%d.%m'))
        assert 'задним числом' in bot.last_screen()
        assert open_db(application).get_session_by_date(_yesterday()) is not None

    _scenario(env, body)


def test_picking_a_day_that_has_a_workout_asks_before_appending(env):
    async def body(application, bot, chat):
        db = open_db(application)
        day = _yesterday()
        session = db.open_session(day)
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)

        await chat.command('start')
        await chat.press('pick_date')
        await chat.press(f'dp:{day.isoformat()}')
        assert 'Дополнить' in bot.last_screen()
        await chat.press(f'dpyes:{day.isoformat()}')
        assert '✅ Lat Pulldown' in ' '.join(bot.last_button_texts())
        assert open_db(application).get_session_by_id(session.id).status == 'open'

    _scenario(env, body)


def test_starting_another_day_closes_the_open_workout(env):
    async def body(application, bot, chat):
        db = open_db(application)
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{_exercise_id(application)}')
        await chat.press('w:40')
        await chat.press('r:10')
        await chat.press('feel:3')
        today_id = _user_data(application)['session_id']

        await chat.command('start')
        await chat.press('pick_date')
        assert 'будет закрыта' in bot.last_screen()
        await chat.press(f'dp:{_yesterday().isoformat()}')
        assert db.get_session_by_id(today_id).status == 'closed'
        assert db.get_open_session().date == _yesterday().isoformat()

    _scenario(env, body)


def test_changing_the_date_of_an_existing_workout(env):
    async def body(application, bot, chat):
        db = open_db(application)
        old = date.today() - timedelta(days=5)
        session = db.open_session(old)
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)
        other = db.open_session(_yesterday())
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=other.id)
        db.close_session(other.id)

        await chat.command('start')
        await chat.press('hist')
        await chat.press(f'hd:{old.isoformat()}')
        assert f'hdate:{old.isoformat()}' in bot.last_buttons()
        await chat.press(f'hdate:{old.isoformat()}')

        await chat.press(f'dp:{_yesterday().isoformat()}')   # that day is taken
        assert 'уже есть тренировка' in bot.last_screen()
        assert db.get_session_by_id(session.id).date == old.isoformat()

        target = date.today() - timedelta(days=3)
        await chat.press(f'dp:{target.isoformat()}')
        assert 'Дата изменена' in bot.last_screen()
        assert db.get_session_by_id(session.id).date == target.isoformat()

    _scenario(env, body)


# --- history day ---

def test_day_screen_has_the_summary_in_the_text_and_names_on_buttons(env):
    async def body(application, bot, chat):
        db = open_db(application)
        session = db.open_session(date(2025, 3, 1))
        for _ in range(3):
            db.add_set('Lat Pulldown', weight=2.5, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)

        await chat.command('start')
        await chat.press('hist')
        await chat.press('hd:2025-03-01')
        assert '<b>Lat Pulldown (Широчайшие)</b> — 2.5×10 ×3 · 😤3' in bot.last_screen()
        assert '1 упр. · подходов: 3' in bot.last_screen()
        assert 'Lat Pulldown (Широчайшие)' in bot.last_button_texts()
        assert not any('· 3' in label for label in bot.last_button_texts())
        assert bot.last_button_texts()[-1].startswith('⬅️')

    _scenario(env, body)


# --- machines ---

def test_archiving_hides_a_machine_but_keeps_history(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _exercise_id(application)
        session = db.open_session(date(2025, 3, 1))
        db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
        db.close_session(session.id)

        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mx:{machine}')
        assert 'В истории: 1 подх. в 1 трен.' in bot.last_screen()
        await chat.press(f'mxarc:{machine}')
        await chat.press(f'mxarcok:{machine}')
        assert 'в архив' in bot.last_screen()
        assert 'Lat Pulldown' not in bot.last_screen().split('Тренажёр убран')[1]

        await chat.press('mxmenu')
        await chat.press('start_session')
        assert not any('Lat Pulldown' in label for label in bot.last_button_texts())
        assert db.exercise_history(machine)               # history is intact

        await chat.command('start')
        await chat.press('machines')
        await chat.press('mxarch')
        await chat.press(f'mx:{machine}')
        await chat.press(f'mxunarc:{machine}')
        assert db.get_exercise_by_id(machine).archived == 0

    _scenario(env, body)


def test_hard_delete_warns_with_numbers_and_needs_confirmation(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _exercise_id(application)
        for day in (1, 2):
            session = db.open_session(date(2025, 3, day))
            db.add_set('Lat Pulldown', weight=40, repetitions=10, feeling=3, session_id=session.id)
            db.add_set('Lat Pulldown', weight=40, repetitions=9, feeling=3, session_id=session.id)
            db.close_session(session.id)

        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mxdel:{machine}')
        assert '<b>4</b> подходов в <b>2</b> тренировках' in bot.last_screen()
        assert db.get_exercise_by_id(machine) is not None
        await chat.press(f'mxdelok:{machine}')
        assert db.get_exercise_by_id(machine) is None
        assert db.get_all_workouts() == []

    _scenario(env, body)


def test_editing_a_machine(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _exercise_id(application)

        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mx:{machine}')

        await chat.press(f'mxe:name:{machine}')
        assert f'mx:{machine}' in bot.last_buttons()      # exit
        await chat.text('Wide Grip Lat Pulldown')
        assert db.get_exercise_by_id(machine).name == 'Wide Grip Lat Pulldown'

        await chat.press(f'mxe:alias:{machine}')
        await chat.text('-')
        assert db.get_exercise_by_id(machine).alias is None

        await chat.press(f'mxe:group:{machine}')
        await chat.press('mxg:5')                          # the catalog is anatomical: Трицепс
        assert db.get_exercise_by_id(machine).target_muscle_group == 'Трицепс'

        await chat.press(f'mxe:step:{machine}')
        await chat.press('mxs:1.25')
        assert db.get_exercise_by_id(machine).weight_step == 1.25

        await chat.press(f'mxwt:bodyweight:{machine}')
        assert db.get_exercise_by_id(machine).weight_type == 'bodyweight'
        assert 'шаг' not in bot.last_screen()

    _scenario(env, body)


def test_machine_name_clash_is_reported_and_nothing_changes(env):
    async def body(application, bot, chat):
        db = open_db(application)
        other = _add_machine(db, 'Pec Deck')
        machine = _exercise_id(application)

        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mxe:name:{machine}')
        await chat.text('Pec Deck')
        assert 'уже есть' in bot.last_screen()
        assert db.get_exercise_by_id(machine).name == 'Lat Pulldown'
        assert db.get_exercise_by_id(other).name == 'Pec Deck'

    _scenario(env, body)


def test_settings_opened_from_the_machine_card_return_to_it(env):
    async def body(application, bot, chat):
        machine = _exercise_id(application)
        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mx:{machine}')
        await chat.press(f'mxset:{machine}')
        assert 'Настройки' in bot.last_screen()
        await chat.press('cfgadd')
        await chat.text('седло')
        await chat.press('cfgv:4')
        assert 'седло — 4' in bot.last_screen()
        await chat.press('cfgback')
        assert 'Lat Pulldown' in bot.last_screen() and 'Группа:' in bot.last_screen()

    _scenario(env, body)


# --- bodyweight ---

def test_bodyweight_exercise_skips_the_weight(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _add_machine(db, 'Neutral Grip Pull Up', weight_type='bodyweight')

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{machine}')
        assert 'Повторения' in bot.last_screen() and 'Вес' not in bot.last_screen()
        assert 'back_after' in bot.last_buttons()
        await chat.text('5')
        await chat.press('feel:2')
        assert 'Подход записан' in bot.last_screen() and '5 повт.' in bot.last_screen()
        row = db.get_all_workouts()[0]
        assert (row.weight, row.repetitions) == (0.0, 5)

        await chat.press('same')
        await chat.press('feel:3')
        assert '#2' in bot.last_screen()

        await chat.press('another_set')
        assert 'Повторения' in bot.last_screen()
        await chat.press('back_after')
        assert 'Что дальше' in bot.last_screen()

    _scenario(env, body)


def test_bodyweight_suggestion_adds_a_rep_after_an_easy_session(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _add_machine(db, 'Dips', weight_type='bodyweight')
        earlier = db.open_session(date.today() - timedelta(days=7))
        for _ in range(2):
            db.add_set('Dips', weight=0.0, repetitions=8, feeling=5, session_id=earlier.id)
        db.close_session(earlier.id)

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{machine}')
        assert '✅ 9 — по плану' in bot.last_button_texts()[0]

    _scenario(env, body)


# --- cardio ---

def _treadmill(db):
    return _add_machine(db, 'Treadmill', alias='Дорожка', exercise_type='cardio',
                        target_muscle_group='Кардио')


def test_cardio_time_is_minutes_unless_a_suffix_says_seconds(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _treadmill(db)

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{machine}')
        assert 'Этап 1' in bot.last_screen()
        assert 'подход' not in bot.last_screen().lower()

        await chat.text('abc')
        assert 'Примеры' in bot.last_screen()
        await chat.text('3')
        assert '3:00' in bot.last_screen() and 'Скорость' in bot.last_screen()
        await chat.text('6,5')
        assert 'Сколько сил осталось' in bot.last_screen()
        await chat.press('feel:3')
        assert 'Этап записан</b> #1' in bot.last_screen() and '3:00 @ 6.5 км/ч' in bot.last_screen()
        assert '➕ Ещё этап' in bot.last_button_texts()

        await chat.press('another_set')
        await chat.text('1:30')
        await chat.text('7')
        await chat.press('feel:4')
        await chat.press('another_set')
        await chat.text('45с')
        await chat.press('s:7')
        await chat.press('feel:4')

        assert [row.time for row in db.get_all_workouts()] == [180, 90, 45]
        await chat.press('next_exercise')
        assert 'этапов: 3' in bot.last_screen()
        assert 'подходов' not in bot.last_screen()

    _scenario(env, body)


def test_cardio_plan_repeats_the_same_numbered_stage_of_last_time(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _treadmill(db)
        earlier = db.open_session(date.today() - timedelta(days=7))
        for seconds, speed in ((180, 6.0), (180, 7.0), (240, 9.0)):
            db.add_set('Treadmill', time=seconds, speed=speed, feeling=3, session_id=earlier.id)
        db.close_session(earlier.id)

        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{machine}')
        assert '⚡ 3:00 @ 6 — как в прошлый раз' in bot.last_button_texts()[0]
        assert 'Прошлый раз' in bot.last_screen() and '3:00@6' in bot.last_screen()
        assert bot.last_button_texts()[2:6] == ['2:00', '2:30', '3:30', '4:00']

        await chat.press('plan')                         # whole stage in one tap
        assert 'Сколько сил осталось' in bot.last_screen()
        await chat.press('feel:3')
        await chat.press('another_set')
        assert '⚡ 3:00 @ 7 — как в прошлый раз' in bot.last_button_texts()[0]   # stage 2, not a copy
        await chat.press('plan')
        await chat.press('feel:3')
        await chat.press('another_set')
        assert '⚡ 4:00 @ 9' in bot.last_button_texts()[0]

    _scenario(env, body)


def test_cardio_reserve_scale_is_reworded(env):
    async def body(application, bot, chat):
        machine = _treadmill(open_db(application))
        await chat.command('start')
        await chat.press('start_session')
        await chat.press(f'ex:{machine}')
        await chat.press('t:180')
        await chat.press('s:7')
        await chat.press('legend')
        assert 'на пределе' in bot.last_screen() and 'запас около одного' not in bot.last_screen()

    _scenario(env, body)


# --- progress charts ---

def test_chart_buttons_redraw_the_message_from_any_state(env):
    async def body(application, bot, chat):
        db = open_db(application)
        machine = _exercise_id(application)
        for index in range(13):
            session = db.open_session(date(2025, 1, 1) + timedelta(days=7 * index))
            db.add_set('Lat Pulldown', weight=40 + index, repetitions=10, feeling=3, session_id=session.id)
            db.close_session(session.id)

        await chat.command('start')
        await chat.press('machines')
        await chat.press(f'mx:{machine}')
        await chat.press(f'mxprog:{machine}')
        photo = [data for endpoint, data in bot._calls if endpoint == 'sendPhoto'][-1]
        labels = [b.text for row in photo['reply_markup'].inline_keyboard for b in row]
        assert labels == ['• Последние 10', 'Всё']
        assert 'Группа:' in bot.last_screen()
        assert f'mxprog:{machine}' in bot.last_buttons()
        assert any(endpoint == 'editMessageReplyMarkup' for endpoint, _ in bot._calls)

        await chat.press(f'pgr:{machine}:main:all')
        assert [endpoint for endpoint, _ in bot._calls].count('editMessageMedia') == 1

    _scenario(env, body)
