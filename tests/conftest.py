from datetime import date

import pytest

from database.database import Database


@pytest.fixture
def db():
    database = Database(':memory:')
    yield database
    database.close()


def log_sets(db: Database, workout_date: date, exercise: str, sets: list[tuple], *, close: bool = True):
    """Add ``(weight, reps, feeling)`` sets to a day (kept open unless ``close``)."""
    session = db.open_session(workout_date)
    for weight, reps, feeling in sets:
        db.add_set(exercise, weight=weight, repetitions=reps, feeling=feeling, session_id=session.id)
    if close:
        db.close_session(session.id)
    return session
