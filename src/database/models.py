"""Typed rows returned by the database layer.

Field order matches the column order used in SELECTs, so plain tuple indexing
(``row[4]``) keeps working next to attribute access (``row.type``).
"""

from typing import NamedTuple


class Exercise(NamedTuple):
    id: int
    name: str
    alias: str | None
    target_muscle_group: str | None
    type: str
    weight_type: str | None
    machine_settings: str | None
    weight_step: float | None

    @property
    def label(self) -> str:
        return self.alias or self.name


class Session(NamedTuple):
    id: int
    date: str
    status: str


class SetRow(NamedTuple):
    id: int
    schedule_id: int
    feeling: int | None
    position: int
    weight: float | None
    repetitions: int | None
    time: int | None
    speed: float | None
    units: str | None
    created_at: str | None = None
