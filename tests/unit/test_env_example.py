"""Contract: `.env.example` and `Settings` cannot drift apart (09 §5, M34).

The example file is the only place a new operator learns which knobs exist. When a
field is added to `Settings` and the example is not updated, onboarding silently
loses a setting — and when a field is renamed, the example keeps advertising a
variable the app now ignores. Both directions are pinned here.
"""

from __future__ import annotations

import re
from pathlib import Path

from reportify.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ENV_EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")

# A documented variable is either active (`FOO=...`) or shown as a commented
# example (`# FOO=...`); optional and secret knobs use the latter on purpose.
DOCUMENTED = re.compile(
    r"^[ \t]*#?[ \t]*(REPORTIFY_[A-Z0-9_]+)[ \t]*=[ \t]*([^\n]*)$", re.MULTILINE
)

SECRET_PREFIXES = ("sk-", "ghp_", "gho_", "xoxb-", "xoxp-", "AKIA", "eyJ")


def _documented() -> dict[str, str]:
    return {name: value for name, value in DOCUMENTED.findall(ENV_EXAMPLE)}


def test_every_setting_is_documented() -> None:
    documented = _documented()
    missing = sorted(
        f"REPORTIFY_{name.upper()}"
        for name in Settings.model_fields
        if f"REPORTIFY_{name.upper()}" not in documented
    )
    assert not missing, f".env.example is missing: {', '.join(missing)}"


def test_no_variable_outside_settings() -> None:
    known = {f"REPORTIFY_{name.upper()}" for name in Settings.model_fields}
    unknown = sorted(set(_documented()) - known)
    assert not unknown, f".env.example documents unknown variables: {', '.join(unknown)}"


def test_example_values_are_placeholders() -> None:
    offenders = sorted(
        name
        for name, value in _documented().items()
        if value.strip() and value.strip().startswith(SECRET_PREFIXES)
    )
    assert not offenders, f".env.example leaks a real-looking secret: {', '.join(offenders)}"
