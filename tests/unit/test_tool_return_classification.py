"""Model-visible tool results are classified honestly (M42).

The regression this pins: a `query_dataset` call whose *arguments* failed validation
was audited as `succeeded`, with the Pydantic text sitting in the summary. The run
then looped on the identical call and died with `loop_detected` — and the audit
trail showed three successes.
"""

from __future__ import annotations

import pytest

from reportify.modules.runtime.runtime import classify_tool_return

PYDANTIC_TEXT = (
    "[{'type': 'value_error', 'loc': ['spec'], 'msg': 'Value error, columns cannot be "
    "combined with aggregates', 'input': {'table': 'public.sales'}}]"
)


def test_plain_result_is_a_success() -> None:
    assert classify_tool_return('{"ok": true, "summary": "查询返回 4 行"}') == ("succeeded", None)


def test_validation_dump_is_a_failed_call() -> None:
    assert classify_tool_return(PYDANTIC_TEXT) == ("failed", "invalid_arguments")


@pytest.mark.parametrize(
    "text",
    [
        "1 validation error for query_dataset",
        '[{"type": "value_error", "loc": ["spec"]}]',
        "[{'loc': ['spec'], 'msg': 'x'}]",
    ],
)
def test_other_validation_shapes_are_recognised(text: str) -> None:
    assert classify_tool_return(text) == ("failed", "invalid_arguments")


def test_unknown_tool_is_a_denial() -> None:
    assert classify_tool_return("Unknown tool name: 'nope'") == ("denied", "unknown_tool")


def test_rejected_approval_is_not_a_failure() -> None:
    assert classify_tool_return("the tool call was denied by the user") == (
        "rejected",
        "approval_rejected",
    )


def test_timeout_is_reported_as_timeout() -> None:
    assert classify_tool_return("tool call timed out after 120s") == ("timeout", "timeout")
