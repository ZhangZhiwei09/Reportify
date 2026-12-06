"""Personal-looking columns keep their shape but lose their values (M37, B4)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from reportify.modules.connectors.profiling import _profile_column
from reportify.modules.connectors.redaction import is_sensitive

EMAILS = ["alice@example.com", "bob@example.com", "carol@example.org"]


@pytest.mark.parametrize(
    "name",
    [
        "email",
        "customerEmail",
        "phone_number",
        "first_name",
        "full_name",
        "date_of_birth",
        "user_ip",
        "credit_card",
        "account_iban",
    ],
)
def test_personal_column_names_are_detected(name: str) -> None:
    assert is_sensitive(name, [])


@pytest.mark.parametrize(
    "name",
    ["column_name", "table_name", "event_status", "duration", "created_at", "first_seen_at"],
)
def test_business_column_names_are_not_personal(name: str) -> None:
    assert not is_sensitive(name, [])


def test_values_can_make_an_innocent_name_personal() -> None:
    assert is_sensitive("note", EMAILS)


def test_a_few_matching_values_are_not_enough() -> None:
    # One address among eight free-text notes must not redact the whole column.
    assert not is_sensitive("note", ["hello", "world", "ok", "done", "note", EMAILS[0], "x", "y"])


def test_short_columns_are_judged_by_name_only() -> None:
    assert not is_sensitive("note", [EMAILS[0], "ok"])


def test_card_numbers_must_pass_luhn() -> None:
    assert is_sensitive("note", ["4111111111111111"] * 3)
    assert not is_sensitive("note", ["4111111111111112"] * 3)


def test_profile_drops_values_for_sensitive_columns() -> None:
    profile = _profile_column("email", pd.Series(EMAILS + [None]), "string")

    assert profile.sensitive is True
    assert profile.sample_values == []
    assert profile.top_values == []
    assert profile.distinct_count == 3
    assert profile.null_ratio == pytest.approx(0.25)
    assert any("redacted" in warning for warning in profile.warnings)


def test_serialized_sensitive_profile_has_no_raw_value() -> None:
    profile = _profile_column("email", pd.Series(EMAILS), "string")

    payload = profile.model_dump_json()
    for email in EMAILS:
        assert email not in payload
    assert json.loads(payload)["sensitive"] is True


def test_business_columns_keep_their_samples() -> None:
    profile = _profile_column("status", pd.Series(["ok", "error", "ok"]), "string")

    assert profile.sensitive is False
    assert profile.sample_values == ["ok", "error"]
    assert profile.top_values[0] == ("ok", 2)


def test_none_mode_redacts_every_column() -> None:
    profile = _profile_column("status", pd.Series(["ok", "error"]), "string", "none")

    assert profile.sensitive is True
    assert profile.sample_values == []


def test_raw_mode_keeps_values_on_purpose() -> None:
    profile = _profile_column("email", pd.Series(EMAILS), "string", "raw")

    assert profile.sensitive is False
    assert profile.sample_values == EMAILS


def test_sensitive_numeric_column_loses_its_extremes() -> None:
    profile = _profile_column("phone", pd.Series([1111111, 2222222, 3333333]), "numeric")

    assert profile.sensitive is True
    assert profile.min is None
    assert profile.max is None
    assert profile.mean is None
    assert profile.distinct_count == 3
