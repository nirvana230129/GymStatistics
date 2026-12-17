"""Machine setup stored as a list of named numbers."""

import json
import re


def _number(raw: str):
    value = float(raw.replace(',', '.'))
    if value == int(value):
        return int(value)
    return value


def parse_settings(raw: str | None) -> tuple[list[dict], str | None]:
    """
    Return structured settings and leftover free text.

    Structured form is a JSON list of {"name", "value"} or lines like "седло - 3".
    """
    if raw is None or not str(raw).strip():
        return [], None

    text = str(raw).strip()
    if text.startswith('['):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            items = []
            for item in data:
                if isinstance(item, dict) and item.get('name'):
                    items.append({'name': str(item['name']).strip(), 'value': item.get('value')})
            return items, None

    items = []
    for line in text.splitlines():
        match = re.match(r'\s*(.+?)\s*[-:–]\s*(-?\d+(?:[.,]\d+)?)\s*$', line)
        if match:
            items.append({'name': match.group(1).strip(), 'value': _number(match.group(2))})
    if items and len(items) == len([line for line in text.splitlines() if line.strip()]):
        return items, None
    return [], text


def dump_settings(items: list[dict]) -> str | None:
    if not items:
        return None
    payload = [{'name': item['name'], 'value': item['value']} for item in items]
    return json.dumps(payload, ensure_ascii=False)


def format_settings(raw: str | None) -> str:
    items, legacy = parse_settings(raw)
    if items:
        return '\n'.join(f"{item['name']} — {item['value']}" for item in items)
    return legacy or ''
