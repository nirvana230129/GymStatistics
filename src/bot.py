"""
Telegram bot for logging gym sets between approaches.

The logging wizard edits one message and removes the number the user just sent,
so the chat does not grow on every step.

Run: ``python src/bot.py`` (needs TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_ID,
taken from the environment or from the ``.env`` file in the project root).
"""

from __future__ import annotations

import asyncio
import logging
import os
import warnings
from pathlib import Path

from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.warnings import PTBUserWarning
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    PersistenceInput,
    PicklePersistence,
    TypeHandler,
    filters,
)

import backup
from backup import safe_snapshot
from localtime import apply_timezone
from handlers import (
    body,
    history,
    machines,
    menu,
    new_exercise,
    progress,
    session,
    settings,
    templates,
    workout_date,
)
from handlers.common import (
    BODY_WEIGHT,
    CHOOSE_EXERCISE,
    DATE_PICK,
    HISTORY,
    MACHINE_INPUT,
    MACHINES,
    MENU,
    NEW_ALIAS,
    NEW_GROUP,
    NEW_NAME,
    NEW_STEP,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    PROGRESS,
    SET_DISTANCE,
    SET_FEELING,
    SET_REPS,
    SET_RPM,
    SET_WEIGHT,
    SETTING_NAME,
    SETTING_VALUE,
    SETTINGS,
    TEMPLATE_INPUT,
    TEMPLATE_PICK,
    TEMPLATES,
    allowed_user_ids,
    auth_gate,
    backup_dir,
    error_handler,
    open_db,
    state_path,
)

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)
# httpx logs every request URL at INFO, and the URL contains the bot token.
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# The wizard is tracked per user, not per message: that is intended.
warnings.filterwarnings('ignore', message='If .per_message=False.*', category=PTBUserWarning)

TEXT = filters.TEXT & ~filters.COMMAND
NEW_CANCEL = CallbackQueryHandler(new_exercise.new_cancel, pattern=r'^newcancel$')


def build_conversation() -> ConversationHandler:
    return ConversationHandler(
        name='gym',
        persistent=True,
        entry_points=[
            CommandHandler('start', menu.cmd_start),
            CommandHandler('cancel', menu.cmd_cancel),
        ],
        states={
            MENU: [
                CallbackQueryHandler(history.history_callback, pattern=r'^hist$'),
                CallbackQueryHandler(menu.menu_callback),
            ],
            CHOOSE_EXERCISE: [CallbackQueryHandler(session.choose_exercise)],
            SET_WEIGHT: [
                CallbackQueryHandler(
                    session.on_weight_choice, pattern=r'^(w|t):|^back_after$|^settings$|^plan$'
                ),
                MessageHandler(TEXT, session.receive_weight),
            ],
            SET_REPS: [
                CallbackQueryHandler(
                    session.on_reps_choice, pattern=r'^(r|s):|^back_weight$|^back_after$'
                ),
                MessageHandler(TEXT, session.receive_reps),
            ],
            SET_RPM: [
                CallbackQueryHandler(session.on_rpm_choice, pattern=r'^rpm:|^back_reps$'),
                MessageHandler(TEXT, session.receive_rpm),
            ],
            SET_DISTANCE: [
                CallbackQueryHandler(session.distance_callback, pattern=r'^distskip$'),
                MessageHandler(TEXT, session.receive_distance),
            ],
            SET_FEELING: [
                CallbackQueryHandler(
                    session.receive_feeling_callback, pattern=r'^feel:|^back_reps$|^legend$'
                ),
                MessageHandler(TEXT, session.receive_feeling_text),
            ],
            SETTINGS: [CallbackQueryHandler(settings.settings_callback, pattern=r'^cfg')],
            SETTING_NAME: [
                CallbackQueryHandler(settings.setting_name_cancel, pattern=r'^cfg'),
                MessageHandler(TEXT, settings.setting_name),
            ],
            SETTING_VALUE: [
                CallbackQueryHandler(settings.setting_value_callback, pattern=r'^cfg'),
                MessageHandler(TEXT, settings.setting_value_text),
            ],
            HISTORY: [CallbackQueryHandler(history.history_callback)],
            PROGRESS: [CallbackQueryHandler(progress.progress_callback, pattern=r'^pg:|^pgmenu$')],
            DATE_PICK: [
                CallbackQueryHandler(workout_date.date_callback, pattern=r'^dp'),
                MessageHandler(TEXT, workout_date.date_text),
            ],
            BODY_WEIGHT: [
                CallbackQueryHandler(body.body_callback, pattern=r'^bw'),
                MessageHandler(TEXT, body.body_text),
            ],
            TEMPLATE_PICK: [CallbackQueryHandler(templates.choice_callback, pattern=r'^tpc')],
            TEMPLATES: [CallbackQueryHandler(templates.templates_callback, pattern=r'^tm')],
            TEMPLATE_INPUT: [
                CallbackQueryHandler(templates.templates_callback, pattern=r'^tm'),
                MessageHandler(TEXT, templates.template_text),
            ],
            MACHINES: [CallbackQueryHandler(machines.machines_callback, pattern=r'^mx')],
            MACHINE_INPUT: [
                CallbackQueryHandler(machines.machines_callback, pattern=r'^mx'),
                MessageHandler(TEXT, machines.machine_text),
            ],
            NEW_NAME: [NEW_CANCEL, MessageHandler(TEXT, new_exercise.new_name)],
            NEW_ALIAS: [
                NEW_CANCEL,
                CallbackQueryHandler(new_exercise.new_alias_skip, pattern=r'^newskip$'),
                MessageHandler(TEXT, new_exercise.new_alias),
            ],
            NEW_GROUP: [
                NEW_CANCEL,
                CallbackQueryHandler(new_exercise.new_group_callback, pattern=r'^grp:'),
                MessageHandler(TEXT, new_exercise.new_group_text),
            ],
            NEW_TYPE: [NEW_CANCEL, CallbackQueryHandler(new_exercise.new_type, pattern=r'^type:')],
            NEW_WEIGHT_TYPE: [
                NEW_CANCEL,
                CallbackQueryHandler(new_exercise.new_weight_type, pattern=r'^wtype:'),
            ],
            NEW_STEP: [
                NEW_CANCEL,
                CallbackQueryHandler(new_exercise.new_step_callback, pattern=r'^step:'),
                MessageHandler(TEXT, new_exercise.new_step),
            ],
        },
        fallbacks=[
            CommandHandler('start', menu.cmd_start),
            CommandHandler('cancel', menu.cmd_cancel),
        ],
        allow_reentry=True,
    )


async def _post_init(application: Application) -> None:
    db = open_db(application)
    safe_snapshot(db, backup_dir())
    if os.environ.get('GYM_TELEGRAM_BACKUP') == '1':
        hour = int(os.environ.get('GYM_BACKUP_HOUR', backup.DEFAULT_BACKUP_HOUR))
        # A plain asyncio task: it must not delay shutdown (PTB awaits its own tasks on stop).
        application.bot_data['nightly_backup'] = asyncio.create_task(
            backup.daily_backup_loop(application, db, backup_dir(), sorted(allowed_user_ids()), hour)
        )
    try:
        await application.bot.set_my_commands([
            BotCommand('start', 'Меню'),
            BotCommand('cancel', 'Отменить ввод и вернуться в меню'),
            BotCommand('export', 'Выгрузить всю историю (JSON)'),
        ])
    except Exception:  # a missing command list must never stop the bot
        logger.warning('Could not register the command list', exc_info=True)


async def _post_shutdown(application: Application) -> None:
    task = application.bot_data.pop('nightly_backup', None)
    if task is not None:
        task.cancel()


def build_application(bot=None) -> Application:
    """Wire handlers, persistence and auth. ``bot`` is injectable for tests."""
    token = os.environ.get('TELEGRAM_BOT_TOKEN')
    if bot is None and not token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is not set')

    # Only per-user wizard state is persisted (bot_data holds the DB connection).
    persistence = PicklePersistence(
        filepath=state_path(),
        store_data=PersistenceInput(bot_data=False, chat_data=False, callback_data=False),
        update_interval=30,
    )
    builder = Application.builder().persistence(persistence).post_init(_post_init).post_shutdown(_post_shutdown)
    application = (builder.bot(bot) if bot is not None else builder.token(token)).build()

    application.add_handler(TypeHandler(Update, auth_gate), group=-1)
    application.add_handler(CommandHandler('export', menu.export_command))
    application.add_handler(build_conversation())
    # Chart buttons work from any state (they only redraw their own message).
    application.add_handler(CallbackQueryHandler(progress.range_callback, pattern=r'^pgr:'))
    # Anything the conversation did not claim (old buttons, text after a restart).
    application.add_handler(CallbackQueryHandler(menu.stale_callback))
    application.add_handler(MessageHandler(TEXT, menu.stray_text))
    application.add_error_handler(error_handler)
    return application


def main() -> None:
    # Read secrets from <project root>/.env; real environment variables win over the file.
    load_dotenv(Path(__file__).resolve().parent.parent / '.env')
    apply_timezone(os.environ.get('GYM_TIMEZONE'))
    # Python 3.14 no longer creates an event loop implicitly, and python-telegram-bot still asks for one.
    asyncio.set_event_loop(asyncio.new_event_loop())
    build_application().run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
