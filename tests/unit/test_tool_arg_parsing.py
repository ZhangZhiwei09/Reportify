"""Tool call arguments are parsed, audited and fingerprinted correctly (M42).

The regression this pins: PydanticAI puts the arguments on the call part as JSON
*text*. The old code only accepted a dict, so `arguments_redacted` was always `{}`
and the loop detector compared `tool_name:{}` — three calls with different
arguments were reported as an infinite loop.
"""

from __future__ import annotations

from types import SimpleNamespace

from reportify.modules.runtime.runtime import _call_args, _fingerprint


def test_dict_arguments_pass_through() -> None:
    part = SimpleNamespace(args={"table": "public.sales"})

    assert _call_args(part) == {"table": "public.sales"}


def test_json_string_arguments_are_parsed() -> None:
    part = SimpleNamespace(args='{"table": "public.sales", "limit": 5}')

    assert _call_args(part) == {"table": "public.sales", "limit": 5}


def test_malformed_arguments_degrade_to_empty() -> None:
    assert _call_args(SimpleNamespace(args="not json")) == {}
    assert _call_args(SimpleNamespace(args=None)) == {}
    assert _call_args(SimpleNamespace(args="[1, 2]")) == {}
    assert _call_args(SimpleNamespace()) == {}


def test_args_as_dict_wins_when_available() -> None:
    part = SimpleNamespace(args="ignored", args_as_dict=lambda: {"resolved": True})

    assert _call_args(part) == {"resolved": True}


def test_different_arguments_produce_different_fingerprints() -> None:
    first = _fingerprint("query_dataset", _call_args(SimpleNamespace(args='{"limit": 5}')))
    second = _fingerprint("query_dataset", _call_args(SimpleNamespace(args='{"limit": 50}')))

    assert first != second
