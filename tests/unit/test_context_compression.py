from __future__ import annotations

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart

from reportify.modules.runtime.context import compress_history


def _user(text: str) -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart(content=text)])


def _assistant(text: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(content=text)])


def test_history_within_budget_is_untouched() -> None:
    history = [_user("hi"), _assistant("hello")]

    kept, digest = compress_history(
        history,
        budget=1_000,
        keep_recent=2,
        digest_chars=100,
    )

    assert kept is history
    assert digest is None


def test_long_history_keeps_recent_turns_and_digests_the_rest() -> None:
    history = [_user(f"第{index}条消息" + "x" * 50) for index in range(10)]

    kept, digest = compress_history(
        history,
        budget=100,
        keep_recent=3,
        digest_chars=800,
    )

    assert len(kept) == 3
    assert digest is not None
    assert digest.dropped_messages == 7
    assert digest.dropped_chars > 0
    # Newest dropped turn is summarised first; the newest turns are kept intact.
    assert "第6条" in digest.text
    assert "第9条" not in digest.text


def test_digest_respects_the_character_cap() -> None:
    history = [_user("y" * 1_000) for _ in range(20)]

    _, digest = compress_history(
        history,
        budget=500,
        keep_recent=1,
        digest_chars=200,
    )

    assert digest is not None
    assert len(digest.text) <= 200
    assert digest.text


def test_empty_history_returns_empty() -> None:
    kept, digest = compress_history([], budget=10, keep_recent=2, digest_chars=10)

    assert kept == []
    assert digest is None


def test_zero_budget_disables_compression() -> None:
    history = [_user("x" * 100)]

    kept, digest = compress_history(
        history,
        budget=0,
        keep_recent=1,
        digest_chars=10,
    )

    assert kept is history
    assert digest is None
