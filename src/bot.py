"""
Telegram bot for logging gym sets between approaches.

The logging wizard edits one message and removes the number the user just sent,
so the chat does not grow on every step.

Run: ``python src/bot.py`` (needs TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_ID,
taken from the environment or from the ``.env`` file in the project root).
"""

from __future__ import annotations

import logging
import os
import warnings
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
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

from backup import safe_snapshot
from handlers import history, menu, new_exercise, progress, session, settings
from handlers.common import (
    CHOOSE_EXERCISE,
    HISTORY,
    MENU,
    NEW_ALIAS,
    NEW_GROUP,
    NEW_NAME,
    NEW_STEP,
    NEW_TYPE,
    NEW_WEIGHT_TYPE,
    PROGRESS,
    SET_FEELING,
    SET_REPS,
    SET_WEIGHT,
    SETTING_NAME,
    SETTING_VALUE,
    SETTINGS,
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
        entry_points=[CommandHandler('start', menu.cmd_start)],
        states={
            MENU: [
                CallbackQueryHandler(history.history_callback, pattern=r'^hist$'),
                CallbackQueryHandler(menu.menu_callback),
            ],
            CHOOSE_EXERCISE: [CallbackQueryHandler(session.choose_exercise)],
            SET_WEIGHT: [
                CallbackQueryHandler(session.on_weight_choice, pattern=r'^(w|t):|^back_after$|^settings$'),
                MessageHandler(TEXT, session.receive_weight),
            ],
            SET_REPS: [
                CallbackQueryHandler(session.on_reps_choice, pattern=r'^(r|s):|^back_weight$'),
                MessageHandler(TEXT, session.receive_reps),
            ],
            SET_FEELING: [
                CallbackQueryHandler(session.receive_feeling_callback, pattern=r'^feel:|^back_reps$'),
                MessageHandler(TEXT, session.receive_feeling_text),
            ],
            SETTINGS: [CallbackQueryHandler(settings.settings_callback, pattern=r'^cfg')],
            SETTING_NAME: [MessageHandler(TEXT, settings.setting_name)],
            SETTING_VALUE: [
                CallbackQueryHandler(settings.setting_value_callback, pattern=r'^cfg'),
                MessageHandler(TEXT, settings.setting_value_text),
            ],
            HISTORY: [CallbackQueryHandler(history.history_callback)],
            PROGRESS: [CallbackQueryHandler(progress.progress_callback, pattern=r'^pg')],
            NEW_NAME: [NEW_CANCEL, MessageHandler(TEXT, new_exercise.new_name)],
            NEW_ALIAS: [NEW_CANCEL, MessageHandler(TEXT, new_exercise.new_alias)],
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
            NEW_STEP: [NEW_CANCEL, MessageHandler(TEXT, new_exercise.new_step)],
        },
        fallbacks=[CommandHandler('start', menu.cmd_start)],
        allow_reentry=True,
    )


async def _post_init(application: Application) -> None:
    safe_snapshot(open_db(application), backup_dir())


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
    builder = Application.builder().persistence(persistence).post_init(_post_init)
    application = (builder.bot(bot) if bot is not None else builder.token(token)).build()

    application.add_handler(TypeHandler(Update, auth_gate), group=-1)
    application.add_handler(CommandHandler('export', menu.export_command))
    application.add_handler(build_conversation())
    # Anything the conversation did not claim (old buttons, text after a restart).
    application.add_handler(CallbackQueryHandler(menu.stale_callback))
    application.add_handler(MessageHandler(TEXT, menu.stray_text))
    application.add_error_handler(error_handler)
    return application


def main() -> None:
    # Read secrets from <project root>/.env; real environment variables win over the file.
    load_dotenv(Path(__file__).resolve().parent.parent / '.env')
    build_application().run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
