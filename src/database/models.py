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
    archived: int = 0
    bar_weight: float | None = None  # fixed bar: the logged weight is bar + 2 x plates per side
    cardio_kind: str | None = None  # 'treadmill' (speed) or 'bike' (resistance and rpm)

    @property
    def label(self) -> str:
        """Real name with the user's own nickname in brackets: ``Pec Deck (Бабочка)``."""
        if self.alias and self.alias != self.name:
            return f'{self.name} ({self.alias})'
        return self.name


class Session(NamedTuple):
    id: int
    date: str
    status: str


class Template(NamedTuple):
    id: int
    name: str
    position: int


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
    level: float | None = None  # bike: resistance level
    rpm_min: int | None = None
    rpm_max: int | None = None
