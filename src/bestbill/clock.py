"""Single source of "today" for the application.

Production code must call :func:`today` instead of ``date.today()`` so tests
and the smoke script can pin the date. Set ``BESTBILL_TODAY=YYYY-MM-DD`` to
override it; this is for testing/smoke use only.
"""

from __future__ import annotations

import os
from datetime import date

ENV_VAR = "BESTBILL_TODAY"


def today() -> date:
    raw = os.environ.get(ENV_VAR)
    if not raw:
        return date.today()
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{ENV_VAR}={raw!r} is not a valid YYYY-MM-DD date") from exc
