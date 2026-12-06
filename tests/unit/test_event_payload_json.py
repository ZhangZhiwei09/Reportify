"""Event payloads are JSONB-safe before they are stored (M42).

The regression this pins: the SDK usage object carries ``Decimal`` cost and
``datetime`` values. Writing them straight into ``run_event.payload`` raised
``TypeError: Object of type Decimal is not JSON serializable`` — after the tools
had already run, so a successful analysis died on its last event.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from reportify.core.jsonable import jsonable


def test_decimal_becomes_float() -> None:
    assert jsonable({"cost": Decimal("0.005065308")}) == {"cost": 0.005065308}


def test_datetimes_become_iso_strings() -> None:
    moment = datetime(2026, 12, 6, 11, 30, tzinfo=UTC)
    assert jsonable({"at": moment, "day": date(2026, 12, 6)}) == {
        "at": moment.isoformat(),
        "day": "2026-12-06",
    }


def test_uuids_become_strings() -> None:
    value = uuid4()
    assert jsonable({"id": value}) == {"id": str(value)}


def test_nested_structures_are_walked() -> None:
    payload = {"usage": {"cost": Decimal("1.5"), "details": [Decimal("0.5")]}}

    assert jsonable(payload) == {"usage": {"cost": 1.5, "details": [0.5]}}


def test_unknown_objects_fall_back_to_str() -> None:
    class Odd:
        def __str__(self) -> str:
            return "odd"

    assert jsonable({"value": Odd()}) == {"value": "odd"}


def test_scalars_pass_through() -> None:
    assert jsonable({"a": 1, "b": 1.5, "c": True, "d": None, "e": "x"}) == {
        "a": 1,
        "b": 1.5,
        "c": True,
        "d": None,
        "e": "x",
    }
