"""Rest countdown after a saved strength set: a live line on the card and a short ping."""

from __future__ import annotations

import asyncio
import logging
import time

from duration import format_clock
from handlers.ui import after_set_keyboard, exercise_card

logger = logging.getLogger(__name__)

CHOICES = (60, 90, 120, 180)
DEFAULT_SECONDS = 90
TICK = 5
PING_TTL = 9


def rest_seconds(context) -> int | None:
    if context.user_data.get('rest_off'):
        return None
    value = context.user_data.get('rest_seconds') or DEFAULT_SECONDS
    return int(value) if value in CHOICES else DEFAULT_SECONDS


def rest_button_label(context) -> str | None:
    seconds = rest_seconds(context)
    if seconds is None:
        return '⏱ Выкл'
    return f'⏱ {seconds} с'


def cycle_rest(context) -> None:
    context.user_data['rest_off'] = False
    current = rest_seconds(context) or DEFAULT_SECONDS
    index = CHOICES.index(current) if current in CHOICES else 1
    context.user_data['rest_seconds'] = CHOICES[(index + 1) % len(CHOICES)]


def stop_rest(context) -> None:
    context.user_data['rest_off'] = True
    prompt = context.user_data.get('prompt')
    cancel_for(context, prompt[0] if prompt else None)


def cancel_for(context, user_id: int | None) -> None:
    if user_id is None:
        return
    timers = context.application.bot_data.get('rest_timers') or {}
    task = timers.pop(user_id, None)
    if task is not None:
        task.cancel()


def start_rest(context, exercise, base_ask: str) -> None:
    """Begin the countdown. Does nothing in tests, where the application is not running."""
    application = context.application
    if not getattr(application, 'running', False):
        return
    seconds = rest_seconds(context)
    user = context.user_data
    prompt = user.get('prompt')
    if seconds is None or not prompt:
        return
    cancel_for(context, prompt[0])
    task = asyncio.create_task(_run(application, context, exercise, base_ask, prompt, seconds))
    application.bot_data.setdefault('rest_timers', {})[prompt[0]] = task


async def _run(application, context, exercise, base_ask, prompt, seconds: int) -> None:
    chat_id, message_id = prompt
    started = time.monotonic()
    label = rest_button_label(context)
    try:
        while True:
            elapsed = time.monotonic() - started
            if elapsed >= seconds:
                break
            line = f'⏱ Отдых {format_clock(elapsed)} / {format_clock(seconds)}'
            text = exercise_card(context, exercise, f'{line}\n\n{base_ask}' if base_ask else line)
            try:
                await application.bot.edit_message_text(
                    text, chat_id=chat_id, message_id=message_id,
                    reply_markup=after_set_keyboard(exercise, rest_label=label),
                    parse_mode='HTML',
                )
            except Exception:
                return
            await asyncio.sleep(min(TICK, seconds - elapsed))
        ping = await application.bot.send_message(
            chat_id=chat_id, text='⏱ Отдых закончился. Следующий подход.',
        )
        await asyncio.sleep(PING_TTL)
        try:
            await application.bot.delete_message(chat_id=chat_id, message_id=ping.message_id)
        except Exception:
            pass
    except asyncio.CancelledError:
        return
    except Exception:
        logger.info('Rest timer stopped', exc_info=True)
    finally:
        timers = application.bot_data.get('rest_timers') or {}
        if timers.get(chat_id) is asyncio.current_task():
            timers.pop(chat_id, None)
