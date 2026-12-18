"""Fixed muscle-group catalog (top of the body to the bottom) and legacy name mapping."""

from __future__ import annotations

CARDIO_GROUP = 'Кардио'

MUSCLE_GROUPS = (
    'Шея',
    'Плечи',
    'Грудь',
    'Спина',
    'Бицепс',
    'Трицепс',
    'Предплечья',
    'Пресс/кор',
    'Ягодицы',
    'Квадрицепс',
    'Бицепс бедра',
    'Икры',
    CARDIO_GROUP,
)

# English names used by older versions of the bot (and imported history).
LEGACY_GROUPS = {
    'neck': 'Шея',
    'shoulders': 'Плечи',
    'delts': 'Плечи',
    'chest': 'Грудь',
    'back': 'Спина',
    'arms (biceps)': 'Бицепс',
    'biceps': 'Бицепс',
    'arms (triceps)': 'Трицепс',
    'triceps': 'Трицепс',
    'forearms': 'Предплечья',
    'abs': 'Пресс/кор',
    'core': 'Пресс/кор',
    'glutes': 'Ягодицы',
    'legs (quadriceps)': 'Квадрицепс',
    'quadriceps': 'Квадрицепс',
    'legs': 'Квадрицепс',
    'legs (hamstrings)': 'Бицепс бедра',
    'hamstrings': 'Бицепс бедра',
    'calves': 'Икры',
    'cardio': CARDIO_GROUP,
}

_CANONICAL = {name.casefold(): name for name in MUSCLE_GROUPS}


def canonical_group(text: str | None) -> str | None:
    """Catalog spelling for a known group (legacy English names included), else the text as is."""
    if text is None:
        return None
    cleaned = text.strip()
    if not cleaned:
        return None
    key = cleaned.casefold()
    return _CANONICAL.get(key) or LEGACY_GROUPS.get(key) or cleaned


def group_sort_key(group: str | None) -> tuple[int, str]:
    """Catalog order first, then custom groups alphabetically, "no group" last."""
    if not group:
        return (len(MUSCLE_GROUPS) + 1, '')
    name = canonical_group(group)
    if name in MUSCLE_GROUPS:
        return (MUSCLE_GROUPS.index(name), '')
    return (len(MUSCLE_GROUPS), name.casefold())


def group_options(existing: list[str]) -> list[str]:
    """The catalog followed by custom groups already used in the database."""
    extra = sorted(
        {canonical_group(item) for item in existing if item} - set(MUSCLE_GROUPS),
        key=str.casefold,
    )
    return [*MUSCLE_GROUPS, *extra]
