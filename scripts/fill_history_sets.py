#!/usr/bin/env python3
"""Add the missing identical sets of the imported history.

A history line with one weight meant three sets, but the importer stored one.
This only touches dates present in the history file, only strength machines
other than pull-ups, and only when the database still has exactly one set.
Safe to run twice. Does not rebuild the database.

    python scripts/fill_history_sets.py /path/to/gym_tracker.db
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))

from database.database import Database
from rebuild_history import HISTORY_PATH, parse_exercise_line

# Names after the later migrations.
CURRENT_NAME = {
    'Neutral Pull Up': 'Neutral Grip Pull Up',
    'Deltoid Machine': 'Seated Machine Row',
    'Barbell Curl': 'Standing Barbell Curl',
}
SKIP = {'Wide Pull Up', 'Neutral Pull Up', 'Neutral Grip Pull Up', 'Treadmill'}


def _history_days(text: str) -> list[tuple[str, list[str]]]:
    days: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('Тренировка') and '—' in line:
            stamp = line.split('—', 1)[1].strip()
            iso = datetime.strptime(stamp, '%d.%m.%Y').date().isoformat()
            current = (iso, [])
            days.append(current)
        elif current is not None and ('—' in line or '–' in line):
            current[1].append(line)
    return days


def fill(db_path: str, history_path: Path = HISTORY_PATH) -> int:
    """Return how many exercises received the two missing sets."""
    db = Database(db_path)
    changed = 0
    try:
        for iso, lines in _history_days(history_path.read_text(encoding='utf-8')):
            session = db.get_session_by_date(date.fromisoformat(iso))
            if session is None:
                continue
            for line in lines:
                parsed = parse_exercise_line(line)
                if parsed is None:
                    continue
                name = CURRENT_NAME.get(parsed['exercise'], parsed['exercise'])
                if parsed['exercise'] in SKIP or name in SKIP:
                    continue
                if len(parsed['sets']) != 3:
                    continue
                weights = {item['weight'] for item in parsed['sets']}
                if len(weights) != 1:
                    continue
                exercise = db.get_exercise(name)
                if exercise is None or exercise.type != 'strength' or exercise.weight_type == 'assisted':
                    continue
                rows = db.get_sets_for_exercise(exercise.name, session_id=session.id)
                if len(rows) != 1:
                    continue
                only = rows[0]
                for _ in range(2):
                    db.add_set(
                        exercise.name,
                        weight=only.weight,
                        repetitions=only.repetitions,
                        feeling=only.feeling,
                        units=only.units,
                        session_id=session.id,
                        created_at=only.created_at,
                    )
                changed += 1
    finally:
        db.close()
    return changed


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('usage: fill_history_sets.py DB')
    print(f'filled {fill(sys.argv[1])} exercises')
