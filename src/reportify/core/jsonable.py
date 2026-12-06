"""Coerce Python objects into the types JSONB accepts (M42).

The model SDK hands back ``Decimal`` cost and ``datetime`` values. Writing them
straight into a JSONB column raises ``TypeError: Object of type Decimal is not JSON
serializable`` — and because that happens *after* the work is done, a successful run
dies on its last write. Every JSONB write path funnels through here instead.
"""

from __future__ import annotations

from datetime import date, datetime
from datetime import time as dt_time
from decimal import Decimal
from typing import Any
from uuid import UUID


def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(item) for item in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date | dt_time):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)
