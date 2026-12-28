#!/usr/bin/env python3
"""
Rebuild gym DB and JSON backup from human history + the pre-bot 2025-02-25 session.

WARNING: this REPLACES the live database with the history file. Sets logged
through the bot after the last import are lost (a .db.bak_* copy is kept).
Use it only to seed a fresh database; day-to-day backups are made by the bot.

Usage:
  .venv/bin/python scripts/rebuild_history.py --force
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from database.database import Database
from database.tables.exercises import ASSISTED, CARDIO, NORMAL, STRENGTH
from machine_settings import dump_settings

HISTORY_PATH = ROOT / 'GymStatistics_history_final_dates.txt'
DB_PATH = ROOT / 'src' / 'database' / 'gym_tracker.db'
BACKUP_JSON = ROOT / 'data' / 'gym_backup.json'

DEFAULT_REPS = 10
DEFAULT_1KM_TIMES = [180, 90, 120, 90, 300]  # mirrors early treadmill blocks

# History nicknames → canonical exercise name in DB.
NAME_MAP = {
    'подтягивания спина': 'Wide Pull Up',
    'подтягивания узкие': 'Neutral Pull Up',
    'ноги снизу вверх': 'Leg Extension',
    'ноги спереди вниз': 'Seated Leg Curl',
    'ноги сверху вниз': 'Seated Leg Curl',
    'соку бучи вира': 'Pec Deck',
    'соку бачи вира': 'Pec Deck',
    'висюля': 'Cable Rope Pushdown',
    'от сердца к солнцу': 'Chest Press Machine',
    'дорожка': 'Treadmill',
    'дельта': 'Deltoid Machine',
    'спина': 'Wide Grip Lat Pulldown',
    'хабибцепц': 'Barbell Curl',
    'бицепс': 'Barbell Curl',
}

EXERCISE_DEFS = [
    {
        'name': 'Wide Pull Up',
        'alias': 'Подтягивания широкие',
        'target_muscle_group': 'Back',
        'exercise_type': STRENGTH,
        'weight_type': ASSISTED,
    },
    {
        'name': 'Neutral Pull Up',
        'alias': 'Подтягивания узкие',
        'target_muscle_group': 'Arms (Biceps)',
        'exercise_type': STRENGTH,
        'weight_type': ASSISTED,
    },
    {
        'name': 'Leg Extension',
        'alias': 'Ноги снизу вверх',
        'target_muscle_group': 'Legs (Quadriceps)',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Seated Leg Curl',
        'alias': 'Ноги спереди вниз',
        'target_muscle_group': 'Legs (Hamstrings)',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Pec Deck',
        'alias': 'Соку бачи вира',
        'target_muscle_group': 'Chest',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Cable Rope Pushdown',
        'alias': 'Висюля',
        'target_muscle_group': 'Arms (Triceps)',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Chest Press Machine',
        'alias': 'От сердца к солнцу',
        'target_muscle_group': 'Chest',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Treadmill',
        'alias': 'Дорожка',
        'target_muscle_group': 'Legs',
        'exercise_type': CARDIO,
        'weight_type': None,
    },
    {
        'name': 'Deltoid Machine',
        'alias': 'Дельта',
        'target_muscle_group': 'Shoulders',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Wide Grip Lat Pulldown',
        'alias': 'Спина',
        'target_muscle_group': 'Back',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
    {
        'name': 'Barbell Curl',
        'alias': 'Хабибцепц',
        'target_muscle_group': 'Arms (Biceps)',
        'exercise_type': STRENGTH,
        'weight_type': NORMAL,
    },
]

# Pre-bot session that is not in the history file.
LEGACY_SESSION = {
    'date': '2025-02-25',
    'status': 'closed',
    'date_note': 'До файла истории; сохранено из прежней БД',
    'entries': [
        {
            'exercise': 'Wide Pull Up',
            'sets': [{'weight': 14.0, 'repetitions': 10, 'feeling': 4, 'units': 'kg'}],
        },
        {
            'exercise': 'Neutral Pull Up',
            'sets': [{'weight': 0.0, 'repetitions': 7, 'feeling': 4, 'units': 'kg'}],
        },
        {
            'exercise': 'Seated Leg Curl',
            'sets': [
                {'weight': 40.0, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
                {'weight': 40.0, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
                {'weight': 40.0, 'repetitions': 10, 'feeling': 5, 'units': 'kg'},
            ],
        },
        {
            'exercise': 'Pec Deck',
            'sets': [
                {'weight': 20.0, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
                {'weight': 20.0, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
                {'weight': 20.0, 'repetitions': 10, 'feeling': 3, 'units': 'kg'},
            ],
        },
        {
            'exercise': 'Cable Rope Pushdown',
            'sets': [
                {'weight': 10.0, 'repetitions': 10, 'feeling': 2, 'units': 'kg'},
                {'weight': 10.0, 'repetitions': 10, 'feeling': 2, 'units': 'kg'},
                {'weight': 10.0, 'repetitions': 10, 'feeling': 2, 'units': 'kg'},
            ],
        },
    ],
}

def _num(raw: str) -> float:
    text = raw.strip().replace(',', '.')
    if '+' in text:
        return round(sum(_num(part) for part in text.split('+')), 4)
    value = float(text)
    return int(value) if value == int(value) else value


def _parse_settings(blob: str | None) -> list[dict]:
    if not blob:
        return []
    text = blob.strip()
    text = re.sub(r'^[\(（]|[\)）]$', '', text).strip()
    items: list[dict] = []
    if re.fullmatch(r'поддержка\s+\d+(?:[.,]\d+)?', text, flags=re.I):
        items.append({'name': 'поддержка', 'value': _num(re.search(r'[\d.,]+', text).group())})
        return items
    if text.lower() in {'без поддержки', 'без поддержки.'}:
        items.append({'name': 'поддержка', 'value': 0})
        return items
    for chunk in re.split(r'\s*;\s*', text):
        chunk = chunk.strip()
        if not chunk:
            continue
        lower = chunk.lower()
        if lower.startswith('это ') or lower in {'самый правый', 'первые 2'}:
            continue
        if lower.endswith(' минимум') or lower == 'ручка минимум':
            name = re.sub(r'\s*минимум$', '', chunk, flags=re.I).strip()
            items.append({'name': name, 'value': 'минимум'})
            continue
        match = re.match(r'(.+?)\s+(\d+(?:[.,]\d+)?)$', chunk)
        if match:
            name = match.group(1).strip()
            if name.lower() == 'это' or name.lower().startswith('это '):
                continue
            items.append({'name': name, 'value': _num(match.group(2))})
            continue
        if not re.search(r'\d', chunk):
            continue
    return [item for item in items if item['name']]


def _assist_weight(settings: list[dict]) -> float | None:
    for item in settings:
        if item['name'].lower() == 'поддержка' and item['value'] is not None:
            return float(item['value'])
    return None


def _parse_feelings(part: str) -> list[int] | None:
    part = part.strip()
    multi = re.match(r'оценки\s+([\d,\s]+)/5', part, flags=re.I)
    if multi:
        return [int(x) for x in re.findall(r'\d+', multi.group(1))]
    single = re.match(r'(\d)/5', part)
    if single:
        return [int(single.group(1))]
    return None


def _expand_weights(spec: str) -> list[float]:
    spec = spec.strip()
    arrow = re.match(
        r'^([\d.+]+)\s*->\s*([\d.+]+)\s*(?:\((\d+)\s*,\s*(\d+)\))?$',
        spec,
    )
    if arrow:
        first, second = _num(arrow.group(1)), _num(arrow.group(2))
        if arrow.group(3):
            n1, n2 = int(arrow.group(3)), int(arrow.group(4))
            return [first] * n1 + [second] * n2
        return [first, second]
    same = re.match(r'^([\d.+]+)\s*\((\d+)\s*,\s*(\d+)\)$', spec)
    if same:
        value = _num(same.group(1))
        return [value] * (int(same.group(2)) + int(same.group(3)))
    if re.fullmatch(r'[\d.+]+', spec):
        return [_num(spec)]
    raise ValueError(f'Cannot parse weight spec: {spec!r}')


def _parse_cardio(body: str) -> tuple[list[dict], list[dict]]:
    settings: list[dict] = []
    settings_match = re.search(r'\(([^)]*)\)\s*$', body)
    if settings_match and 'мин @' not in settings_match.group(1):
        # trailing feeling may sit before settings; handle below
        pass

    # Strip trailing feeling / settings
    work = body
    feel_match = re.search(r'(?:;|,)?\s*((?:оценки\s+[\d,\s]+/5)|(?:\d/5))\s*(?:\(([^)]*)\))?\s*$', work)
    if feel_match:
        feelings = _parse_feelings(feel_match.group(1))
        if feel_match.group(2):
            settings = _parse_settings(feel_match.group(2))
        work = work[: feel_match.start()].rstrip(' ;,')
    else:
        feelings = None

    intervals: list[tuple[int, float]] = []
    timed = re.findall(
        r'(\d+(?:[.,]\d+)?)\s*мин\s*@\s*(\d+(?:[.,]\d+)?)',
        work,
        flags=re.I,
    )
    if timed:
        for minutes, speed in timed:
            intervals.append((int(round(float(minutes.replace(',', '.')) * 60)), _num(speed)))
    else:
        speeds_match = re.search(r'скорости\s+(.+)$', work, flags=re.I)
        if speeds_match:
            speeds = [_num(x) for x in re.split(r'[;,\s]+', speeds_match.group(1).strip()) if x]
            times = DEFAULT_1KM_TIMES
            if len(speeds) != len(times):
                # stretch/shrink default block to speed count
                chunk = max(60, int(sum(DEFAULT_1KM_TIMES) / max(len(speeds), 1)))
                times = [chunk] * len(speeds)
                # keep a longer cooldown on the last segment when possible
                if len(times) >= 2:
                    times[-1] = max(times[-1], 300)
            intervals = list(zip(times, speeds))
        else:
            raise ValueError(f'Cannot parse treadmill line: {body!r}')

    if feelings is None:
        feelings = [None] * len(intervals)
    elif len(feelings) == 1:
        feelings = feelings * len(intervals)
    elif len(feelings) != len(intervals):
        # pad / trim
        if len(feelings) < len(intervals):
            feelings = feelings + [feelings[-1]] * (len(intervals) - len(feelings))
        else:
            feelings = feelings[: len(intervals)]

    sets = [
        {'time': time_s, 'speed': speed, 'feeling': feeling, 'units': 'kph'}
        for (time_s, speed), feeling in zip(intervals, feelings)
    ]
    return sets, settings


def _parse_strength(name: str, body: str, *, assisted: bool) -> tuple[list[dict], list[dict]]:
    settings: list[dict] = []
    work = body.strip()
    paren = re.search(r'\(([^)]*)\)\s*$', work)
    if paren:
        settings = _parse_settings(paren.group(1))
        work = work[: paren.start()].rstrip(' ;')

    feelings = None
    feel_match = re.search(r'(?:;|,)?\s*((?:оценки\s+[\d,\s]+/5)|(?:\d/5))\s*$', work)
    if feel_match:
        feelings = _parse_feelings(feel_match.group(1))
        work = work[: feel_match.start()].rstrip(' ;')

    work = work.strip(' ;')
    if not work:
        raise ValueError(f'Empty strength body for {name}')

    if assisted:
        # "9; 4/5" already stripped feeling → "9"  OR "9" with feeling in settings path
        # Also "8; 3/5 (поддержка 14)" 
        reps_match = re.fullmatch(r'(\d+)', work)
        if not reps_match:
            # rare "weight" style should not happen for pull-ups
            raise ValueError(f'Assisted line needs reps: {name} — {body!r}')
        reps = int(reps_match.group(1))
        weight = _assist_weight(settings)
        if weight is None:
            weight = 0.0
        feeling = feelings[0] if feelings else None
        return (
            [{'weight': weight, 'repetitions': reps, 'feeling': feeling, 'units': 'kg'}],
            settings,
        )

    # machine / free weight: weight specs, default 10 reps
    try:
        weights = _expand_weights(work)
    except ValueError:
        # "30" already handled; "2.5" ok
        raise

    # A bare weight ("40") or one score ("40; 2/5") means three identical sets.
    if len(weights) == 1 and (feelings is None or len(feelings) == 1):
        weights = weights * 3

    if feelings is None:
        feelings = [None] * len(weights)
    elif len(feelings) == 1:
        feelings = feelings * len(weights)
    elif len(feelings) != len(weights):
        parts = re.match(r'^([\d.+]+)\s*->\s*([\d.+]+)$', work)
        if parts and len(feelings) > len(weights):
            w1, w2 = _num(parts.group(1)), _num(parts.group(2))
            weights = [w1] + [w2] * (len(feelings) - 1)
        elif len(weights) == 1 and len(feelings) > 1:
            # "32.5; оценки 5,4,3/5" → three sets at the same weight
            weights = weights * len(feelings)
        elif len(feelings) < len(weights):
            feelings = feelings + [feelings[-1]] * (len(weights) - len(feelings))
        else:
            feelings = feelings[: len(weights)]

    sets = [
        {
            'weight': weight,
            'repetitions': DEFAULT_REPS,
            'feeling': feeling,
            'units': 'kg',
        }
        for weight, feeling in zip(weights, feelings)
    ]
    return sets, settings


def parse_exercise_line(line: str) -> dict | None:
    if '—' not in line and '–' not in line:
        return None
    line = line.replace('–', '—')
    name_raw, body = line.split('—', 1)
    name_key = name_raw.strip().casefold()
    if name_key not in NAME_MAP:
        raise KeyError(f'Unknown exercise nickname: {name_raw.strip()!r}')
    exercise = NAME_MAP[name_key]
    body = body.strip()
    if exercise == 'Treadmill':
        sets, settings = _parse_cardio(body)
    else:
        assisted = exercise in {'Wide Pull Up', 'Neutral Pull Up'}
        sets, settings = _parse_strength(name_raw.strip(), body, assisted=assisted)
    return {'exercise': exercise, 'sets': sets, 'settings': settings}


def _parse_header(line: str) -> tuple[int, str, str | None]:
    match = re.match(r'Тренировка\s+(\d+)\s+—\s+(.+)$', line.strip())
    if not match:
        raise ValueError(f'Bad header: {line!r}')
    number = int(match.group(1))
    rest = match.group(2).strip()
    exact = re.match(r'^(\d{2})\.(\d{2})\.(\d{4})(?:\s*\(([^)]*)\))?$', rest)
    if not exact:
        raise ValueError(f'Expected exact dd.mm.yyyy date in: {line!r}')
    iso = f'{exact.group(3)}-{exact.group(2)}-{exact.group(1)}'
    note = exact.group(4)
    return number, iso, note


def parse_history(path: Path) -> list[dict]:
    sessions: list[dict] = []
    current: dict | None = None
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.upper().startswith('ИСТОРИЯ'):
            continue
        if line.startswith('Тренировка'):
            if current is not None:
                sessions.append(current)
            number, iso, note = _parse_header(line)
            current = {
                'number': number,
                'date': iso,
                'status': 'closed',
                'date_note': note,
                'entries': [],
            }
            continue
        if current is None:
            continue
        parsed = parse_exercise_line(line)
        if parsed is None:
            continue
        # merge repeated exercise into one entry (e.g. second pull-up drop set)
        if current['entries'] and current['entries'][-1]['exercise'] == parsed['exercise']:
            current['entries'][-1]['sets'].extend(parsed['sets'])
            if parsed['settings']:
                current['entries'][-1]['settings'] = parsed['settings']
        elif any(entry['exercise'] == parsed['exercise'] for entry in current['entries']):
            # same exercise later after others — append sets to existing block
            for entry in current['entries']:
                if entry['exercise'] == parsed['exercise']:
                    entry['sets'].extend(parsed['sets'])
                    if parsed['settings']:
                        entry['settings'] = parsed['settings']
                    break
        else:
            current['entries'].append(parsed)
    if current is not None:
        sessions.append(current)
    return sessions


def build_backup(history_sessions: list[dict]) -> dict:
    sessions = [LEGACY_SESSION]
    for item in history_sessions:
        sessions.append(
            {
                'date': item['date'],
                'status': 'closed',
                'date_note': item.get('date_note'),
                'source': f"Тренировка {item['number']:02d}",
                'entries': [
                    {
                        'exercise': entry['exercise'],
                        'sets': entry['sets'],
                        'settings': entry.get('settings') or [],
                    }
                    for entry in item['entries']
                ],
            }
        )
    # chronological
    sessions.sort(key=lambda row: row['date'])
    return {
        'version': 1,
        'format': 'gymstatistics-backup',
        'exported_at': datetime.now().isoformat(timespec='seconds'),
        'notes': (
            'Канонический бэкап: упражнения + закрытые сессии с подходами. '
            'Человекочитаемый исходник — GymStatistics_history_final_dates.txt. '
            'Плюс сессия 2025-02-25 из прежней БД (её нет в файле истории).'
        ),
        'exercises': EXERCISE_DEFS,
        'sessions': sessions,
    }


def wipe_and_seed_exercises(db: Database) -> None:
    db._cursor.execute('DELETE FROM Workouts')
    db._cursor.execute('DELETE FROM Schedule')
    db._cursor.execute('DELETE FROM Sessions')
    db._cursor.execute('DELETE FROM Exercises')
    db._cursor.execute("DELETE FROM sqlite_sequence WHERE name IN ('Workouts','Schedule','Sessions','Exercises')")
    db.commit()
    for spec in EXERCISE_DEFS:
        kwargs = {
            'exercise_name': spec['name'],
            'alias': spec['alias'],
            'target_muscle_group': spec['target_muscle_group'],
            'exercise_type': spec['exercise_type'],
        }
        if spec['exercise_type'] == CARDIO:
            db.add_exercise(**kwargs)
        else:
            db.add_exercise(**kwargs, weight_type=spec['weight_type'])


def apply_settings(db: Database, exercise_name: str, settings: list[dict]) -> None:
    useful = []
    for item in settings:
        if item.get('value') is None:
            continue
        if item['name'].lower() == 'поддержка':
            # assisted weight lives on the set; keep as machine note only if non-zero pattern needed
            continue
        useful.append({'name': item['name'], 'value': item['value']})
    if not useful:
        return
    db.update_machine_settings(exercise_name, dump_settings(useful))


def load_backup_into_db(db: Database, backup: dict) -> None:
    wipe_and_seed_exercises(db)
    for session in backup['sessions']:
        workout_date = date.fromisoformat(session['date'])
        opened = db.open_session(workout_date)
        for entry in session['entries']:
            apply_settings(db, entry['exercise'], entry.get('settings') or [])
            for set_row in entry['sets']:
                payload = {k: v for k, v in set_row.items() if v is not None or k in {'weight'}}
                # weight 0.0 must be kept for unassisted pull-ups
                db.add_set(entry['exercise'], session_id=opened[0], **payload)
        db.close_session(opened[0])


def main() -> None:
    if '--force' not in sys.argv[1:]:
        sys.exit(
            'Refusing to overwrite the live database. '
            'Re-run with --force if that is really what you want.'
        )
    history = parse_history(HISTORY_PATH)
    backup = build_backup(history)
    BACKUP_JSON.parent.mkdir(parents=True, exist_ok=True)
    BACKUP_JSON.write_text(
        json.dumps(backup, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )

    if DB_PATH.exists():
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        shutil.copy2(DB_PATH, DB_PATH.with_suffix(f'.db.bak_{stamp}'))

    db = Database(str(DB_PATH))
    try:
        load_backup_into_db(db, backup)
        dates = db.get_all_dates()
        print(f'Backup: {BACKUP_JSON} ({len(backup["sessions"])} sessions)')
        print(f'DB dates ({len(dates)}): {dates[0]} … {dates[-1]}')
        open_session = db.get_open_session()
        print('Open session:', open_session)
    finally:
        db.close()


if __name__ == '__main__':
    main()
