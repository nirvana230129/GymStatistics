"""Timezone of the bot process, independent of the machine's own setting.

A server may keep UTC for other services (a VPN, say); the bot still has to decide what
«today» is in the user's timezone, otherwise a workout at 01:00 lands on yesterday.
"""

from __future__ import annotations

import os
import time
from zoneinfo import ZoneInfo


def apply_timezone(name: str | None) -> str | None:
    """
    Make ``date.today()`` / ``datetime.now()`` follow ``name`` for this process only.

    :param name: an IANA zone such as ``Europe/Moscow``; empty keeps the system zone
    :raises zoneinfo.ZoneInfoNotFoundError: for an unknown zone (a typo must not pass silently)
    """
    if not name:
        return None
    ZoneInfo(name)  # validates the name and that tzdata is installed
    os.environ['TZ'] = name
    time.tzset()
    return name
