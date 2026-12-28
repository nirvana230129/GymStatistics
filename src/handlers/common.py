"""Shared plumbing for Telegram handlers: states, config, message editing, auth."""

from __future__ import annotations

import html
import logging
import os
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ApplicationHandlerStop, ContextTypes

from database.database import Database

logger = logging.getLogger(__name__)

HTML = ParseMode.HTML
ACCEPT_DEFAULT = frozenset({'', 'ok', 'да', '+'})
SRC_DIR = Path(__file__).resolve().parent.parent

(
    MENU,
    CHOOSE_EXERCISE,
    SET_WEIGHT,
    SET_REPS,
    SET_FEELING,
    SETTINGS,
    SETTING_NAME,
    SETTING_VALUE,
    HISTORY,
    NEW_NAME,
    NEW_ALIAS,
    NEW_GROUP,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    NEW_STEP,
    PROGRESS,
    DATE_PICK,
    MACHINES,
    MACHINE_INPUT,
    BODY_WEIGHT,
    TEMPLATE_PICK,
    TEMPLATES,
    TEMPLATE_INPUT,
    SET_RPM,
    SET_DISTANCE,
) = range(25)  # new states are only ever appended: the saved wizard state is stored by number


def esc(value) -> str:
    return html.escape(str(value))


def clear_transient(context) -> None:
    """Forget any half-finished input (set draft, wizard, settings, date, machine edit)."""
    data = context.user_data
    for key in (
        'new_exercise', 'setting_name', 'setting_index', 'settings_origin', 'machine_edit',
        'date_mode', 'date_move_session', 'date_pending', 'return_to', 'new_origin', 'bw_origin',
        'tpl_input', 'tpl_edit', 'add_to_session', 'history_pick', 'distance_target',
    ):
        data.pop(key, None)
    data['editing_set_id'] = None
    data['draft'] = {}


# --- configuration ---

def allowed_user_ids() -> set[int]:
    raw = os.environ.get('TELEGRAM_ALLOWED_USER_ID', '')
    return {int(part) for part in raw.split(',') if part.strip()}


def db_path() -> str:
    return os.environ.get('GYM_DB_PATH', str(SRC_DIR / 'database' / 'gym_tracker.db'))


def backup_dir() -> str:
    return os.environ.get('GYM_BACKUP_DIR', str(SRC_DIR.parent / 'backups'))


def state_path() -> str:
    return os.environ.get('GYM_STATE_PATH', str(Path(db_path()).with_name('bot_state.pickle')))


def open_db(application) -> Database:
    """The single shared connection, created on first use."""
    if 'db' not in application.bot_data:
        application.bot_data['db'] = Database(db_path())
    return application.bot_data['db']


def get_db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    return open_db(context.application)


# --- Telegram helpers ---

async def safe_answer(query, text: str | None = None, *, show_alert: bool = False) -> None:
    """Acknowledge a button press without aborting the conversation on network blips."""
    if query is None:
        return
    try:
        await query.answer(text=text, show_alert=show_alert)
    except (BadRequest, NetworkError, TimedOut) as error:
        logger.info('Callback answer skipped: %s', error)


async def _call_with_retry(action, *, attempts: int = 2):
    last_error = None
    for attempt in range(attempts):
        try:
            return await action()
        except (NetworkError, TimedOut) as error:
            last_error = error
            logger.info('Telegram call failed (attempt %s/%s): %s', attempt + 1, attempts, error)
        except BadRequest as error:
            if 'not modified' in str(error).lower():
                return None
            raise
    if last_error is not None:
        logger.warning('Telegram call gave up: %s', last_error)
    return None


async def _drop_user_message(update: Update) -> None:
    if update.message is None:
        return
    try:
        await update.message.delete()
    except (BadRequest, NetworkError, TimedOut):
        pass


async def _send_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, markup) -> None:
    sent = await _call_with_retry(
        lambda: context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text,
            reply_markup=markup,
            parse_mode=HTML,
        )
    )
    if sent is not None:
        context.user_data['prompt'] = (sent.chat_id, sent.message_id)


async def _retire_prompt(context, stored) -> None:
    """Drop the old wizard message, or at least its buttons when Telegram refuses (older than 48 h)."""
    if not stored:
        return
    try:
        await context.bot.delete_message(chat_id=stored[0], message_id=stored[1])
        return
    except (BadRequest, NetworkError, TimedOut):
        pass
    try:
        await context.bot.edit_message_reply_markup(
            chat_id=stored[0], message_id=stored[1], reply_markup=None
        )
    except (BadRequest, NetworkError, TimedOut):
        pass


async def show(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    markup=None,
    *,
    fresh: bool = False,
    replace: bool = False,
) -> None:
    """
    Edit the current wizard message and drop the user's number so the chat stays put.

    ``fresh=True`` sends a new message instead (used after a photo so the controls
    end up below it); the previous prompt loses its keyboard.
    ``replace=True`` is for /start: a new message at the bottom of the chat, and the
    old prompt is deleted so it does not stay buried under newer messages.
    """
    await _drop_user_message(update)
    stored = context.user_data.get('prompt')

    if replace:
        await _retire_prompt(context, stored)
        context.user_data.pop('prompt', None)
        await _send_prompt(update, context, text, markup)
        return

    if fresh:
        old = stored
        if update.callback_query is not None and update.callback_query.message is not None:
            message = update.callback_query.message
            old = (message.chat_id, message.message_id)
        if old:
            try:
                await context.bot.edit_message_reply_markup(
                    chat_id=old[0], message_id=old[1], reply_markup=None
                )
            except (BadRequest, NetworkError, TimedOut):
                pass
        await _send_prompt(update, context, text, markup)
        return

    query = update.callback_query
    if query is not None and query.message is not None:
        await _call_with_retry(
            lambda: query.edit_message_text(text, reply_markup=markup, parse_mode=HTML)
        )
        context.user_data['prompt'] = (query.message.chat_id, query.message.message_id)
        return

    if stored:
        try:
            await context.bot.edit_message_text(
                text,
                chat_id=stored[0],
                message_id=stored[1],
                reply_markup=markup,
                parse_mode=HTML,
            )
            return
        except BadRequest as error:
            if 'not modified' in str(error).lower():
                return
            logger.info('Prompt edit failed, sending a new message: %s', error)
        except (NetworkError, TimedOut) as error:
            logger.info('Prompt edit network error, retrying once: %s', error)
            edited = await _call_with_retry(
                lambda: context.bot.edit_message_text(
                    text,
                    chat_id=stored[0],
                    message_id=stored[1],
                    reply_markup=markup,
                    parse_mode=HTML,
                ),
                attempts=1,
            )
            if edited is not None:
                return

    await _send_prompt(update, context, text, markup)


# --- app-level handlers ---

async def auth_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every handler: strangers never reach the bot logic."""
    user = update.effective_user
    if user is not None and user.id in allowed_user_ids():
        from rest_timer import cancel_for
        chat = update.effective_chat
        cancel_for(context, chat.id if chat is not None else user.id)
        return
    if update.callback_query is not None:
        await safe_answer(update.callback_query, 'Доступ запрещён.', show_alert=True)
    elif update.message is not None:
        await update.message.reply_text('Доступ запрещён.')
    raise ApplicationHandlerStop


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = context.error
    if isinstance(error, (NetworkError, TimedOut)):
        logger.warning('Network problem: %s', error)
        return
    logger.error('Unhandled error', exc_info=error)
    if isinstance(update, Update) and update.effective_chat is not None:
        try:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text='Что-то пошло не так. Нажми /start.',
            )
        except (BadRequest, NetworkError, TimedOut):
            pass
