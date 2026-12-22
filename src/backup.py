"""Database snapshots and a portable JSON export."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from database.database import Database

logger = logging.getLogger(__name__)

SNAPSHOT_PREFIX = 'gym_'
DEFAULT_KEEP = 14


def snapshot(db: Database, directory: str | Path, keep: int = DEFAULT_KEEP) -> Path:
    """Copy the live database into ``directory`` and keep only the newest ``keep`` copies."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    target = directory / f'{SNAPSHOT_PREFIX}{stamp}.db'
    db.backup_to(target)

    copies = sorted(directory.glob(f'{SNAPSHOT_PREFIX}*.db'))
    for old in copies[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)
    return target


def safe_snapshot(db: Database, directory: str | Path, keep: int = DEFAULT_KEEP) -> Path | None:
    """Like :func:`snapshot` but never raises: a failed backup must not break logging."""
    try:
        return snapshot(db, directory, keep)
    except Exception:
        logger.exception('Database snapshot failed')
        return None


def export_json(db: Database) -> dict:
    """Exercises plus every session with its sets, independent of the SQLite layout."""
    exercises = db.get_all_exercises()
    sessions = []
    for session in db.get_all_sessions():
        log = db.session_log(date.fromisoformat(session.date))
        sessions.append({
            'date': session.date,
            'status': session.status,
            'entries': [
                {
                    'exercise': entry['name'],
                    'sets': [
                        {key: value for key, value in item.items() if key not in ('id', 'position')}
                        for item in entry['sets']
                    ],
                }
                for entry in log
            ],
        })
    return {
        'version': 2,
        'format': 'gymstatistics-backup',
        'exported_at': datetime.now().isoformat(timespec='seconds'),
        'exercises': [
            {
                'name': item.name,
                'alias': item.alias,
                'target_muscle_group': item.target_muscle_group,
                'exercise_type': item.type,
                'weight_type': item.weight_type,
                'weight_step': item.weight_step,
                'machine_settings': item.machine_settings,
            }
            for item in exercises
        ],
        'sessions': sessions,
        'templates': [
            {'name': item.name, 'exercises': [ex.name for ex in db.template_exercises(item.id)]}
            for item in db.templates()
        ],
        'body_weights': [
            {'date': day.isoformat(), 'kg': kg} for day, kg in db.body_weights()
        ],
    }


# --- a copy of the database in the owner's Telegram chat ---

DEFAULT_BACKUP_HOUR = 4


def seconds_until(hour: int, now: datetime | None = None) -> float:
    """Seconds until the next ``hour``:00 local time (tomorrow's when it has just passed)."""
    now = now or datetime.now()
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def send_backup(bot, db: Database, directory: str | Path, chat_ids) -> int:
    """Snapshot the database and send the file to every chat. Returns how many chats got it."""
    path = snapshot(db, directory)
    sent = 0
    for chat_id in chat_ids:
        try:
            with open(path, 'rb') as handle:
                await bot.send_document(
                    chat_id=chat_id,
                    document=handle,
                    filename=f'gym_{date.today():%Y%m%d}.db',
                    caption=f'Копия базы на {date.today():%d.%m.%Y}',
                    disable_notification=True,
                )
            sent += 1
        except Exception:
            logger.exception('Could not send the database copy to %s', chat_id)
    return sent


async def daily_backup_loop(application, db: Database, directory, chat_ids, hour: int = DEFAULT_BACKUP_HOUR) -> None:
    """Send the copy every night; a failed run is logged and the loop carries on."""
    while True:
        await asyncio.sleep(seconds_until(hour))
        try:
            await send_backup(application.bot, db, directory, chat_ids)
        except Exception:
            logger.exception('Nightly database copy failed')
