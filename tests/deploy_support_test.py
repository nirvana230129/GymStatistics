"""Pieces that make running on a server safe: the process timezone and the nightly database copy."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import date, datetime
from zoneinfo import ZoneInfoNotFoundError

import pytest

from app_e2e_test import FakeBot
from backup import seconds_until, send_backup
from localtime import apply_timezone


@pytest.fixture
def restore_timezone():
    before = os.environ.get('TZ')
    yield
    if before is None:
        os.environ.pop('TZ', None)
    else:
        os.environ['TZ'] = before
    time.tzset()


def test_the_process_timezone_changes_what_now_is(restore_timezone):
    apply_timezone('Pacific/Kiritimati')  # UTC+14
    ahead = datetime.now()
    apply_timezone('Pacific/Pago_Pago')  # UTC-11
    behind = datetime.now()
    assert (ahead - behind).total_seconds() > 24 * 3600 - 60


def test_an_empty_timezone_changes_nothing_and_a_typo_is_loud(restore_timezone):
    before = os.environ.get('TZ')
    assert apply_timezone(None) is None and apply_timezone('') is None
    assert os.environ.get('TZ') == before
    with pytest.raises(ZoneInfoNotFoundError):
        apply_timezone('Europe/Nowhere')


def test_the_nightly_copy_waits_for_the_next_run_hour():
    assert seconds_until(4, datetime(2026, 12, 22, 3, 0)) == 3600
    assert seconds_until(4, datetime(2026, 12, 22, 5, 0)) == 23 * 3600
    assert seconds_until(4, datetime(2026, 12, 22, 4, 0)) == 24 * 3600  # exactly on the hour: tomorrow


def test_the_copy_of_the_database_reaches_every_chat(db, tmp_path):
    db.add_exercise('A')
    bot = FakeBot()

    async def run():
        await bot.initialize()
        return await send_backup(bot, db, tmp_path / 'snapshots', [11, 22])

    assert asyncio.run(run()) == 2
    sent = [data for endpoint, data in bot._calls if endpoint == 'sendDocument']
    assert [item['chat_id'] for item in sent] == [11, 22]
    assert f'{date.today():%d.%m.%Y}' in sent[0]['caption']
    assert list((tmp_path / 'snapshots').glob('gym_*.db'))
