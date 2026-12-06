"""Detect columns whose values must not leave the database (M37, backlog B4).

Profiling is the one place where raw cell values travel out of PostgreSQL: into
``column_metadata.stats`` (readable in the console) and into the ``profile_dataset``
tool result (sent to the model). A column that looks personal — by name or by the
shape of its values — keeps only its shape statistics; the values are dropped.

Detection is deliberately conservative in both directions: a bare ``name`` token is
not sensitive (``column_name`` is not a person), and a credit-card match must pass
Luhn, so a random 16-digit number is not mistaken for one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

# Matched against tokens produced by splitting on non-alphanumerics and camelCase.
# ``name`` is intentionally absent: ``table_name``/``column_name`` are not people.
SENSITIVE_TOKENS = frozenset(
    {
        "email",
        "mail",
        "phone",
        "mobile",
        "tel",
        "surname",
        "nickname",
        "address",
        "addr",
        "street",
        "postcode",
        "zip",
        "ssn",
        "passport",
        "license",
        "iban",
        "card",
        "account",
        "ip",
        "token",
        "password",
        "secret",
        "cookie",
        "birth",
        "dob",
    }
)

# Multi-word names survive tokenisation as ``first_name`` only when the original
# separator is kept, so they are matched against the joined token string instead.
SENSITIVE_PHRASES = frozenset(
    {
        "first_name",
        "last_name",
        "full_name",
        "social_security",
        "credit_card",
    }
)

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
IPV4 = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
SSN = re.compile(r"^\d{3}-\d{2}-\d{4}$")
IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")
CARD = re.compile(r"^\d{13,19}$")
PHONE = re.compile(r"^\+?\d[\d\s().-]{6,}$")
DATE_LIKE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")

# One stray value must not redact a whole column, and two values are not enough to
# establish a pattern.
MIN_MATCH_RATIO = 0.5
MIN_VALUES = 3

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD = re.compile(r"[^a-z0-9]+")


def is_sensitive(name: str, values: Sequence[Any]) -> bool:
    """True when a column is personal by name, or its values look personal."""
    tokens = _tokens(name)
    if SENSITIVE_TOKENS.intersection(tokens):
        return True
    if any(phrase in "_".join(tokens) for phrase in SENSITIVE_PHRASES):
        return True
    return _looks_personal(values)


def _tokens(name: str) -> list[str]:
    lowered = _CAMEL.sub("_", name).lower()
    return [token for token in _WORD.split(lowered) if token]


def _looks_personal(values: Sequence[Any]) -> bool:
    checked = [str(value) for value in values if value is not None][:20]
    if len(checked) < MIN_VALUES:
        return False
    matches = sum(1 for value in checked if _matches(value))
    return matches / len(checked) >= MIN_MATCH_RATIO


def _matches(value: str) -> bool:
    candidate = value.strip()
    if not candidate:
        return False
    if EMAIL.match(candidate) or IPV4.match(candidate) or SSN.match(candidate):
        return True
    if IBAN.match(candidate) and any(char.isdigit() for char in candidate):
        return True
    if CARD.match(candidate) and _luhn(candidate):
        return True
    if DATE_LIKE.match(candidate):
        # A date is not a phone number, however many separators it has.
        return False
    return _looks_like_phone(candidate)


def _looks_like_phone(value: str) -> bool:
    """Phone numbers carry a country code or separators; digit runs do not.

    Without that distinction every long integer (order ids, epoch millis) would
    look like a phone number.
    """
    if not PHONE.match(value) or _digit_count(value) < 7:
        return False
    return value.startswith("+") or any(sep in value for sep in (" ", "-", "(", ")", "."))


def _digit_count(value: str) -> int:
    return sum(1 for char in value if char.isdigit())


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0
