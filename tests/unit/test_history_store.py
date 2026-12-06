"""History blobs are stored compressed but read in both shapes (M40, B3)."""

from __future__ import annotations

import json

import pytest

from reportify.core.history import GZIP_PREFIX, HistoryUnreadable, decode, encode, is_compressed

MESSAGES = [
    {
        "kind": "request",
        "parts": [{"part_kind": "user-prompt", "content": "分析近 30 天的销售额"}],
    },
    {
        "kind": "response",
        "parts": [{"part_kind": "text", "content": "先确认口径。"}],
    },
]


def test_roundtrip_preserves_the_message_list() -> None:
    assert decode(encode(MESSAGES)) == MESSAGES


def test_encoded_blob_is_compressed_and_marked() -> None:
    blob = encode(MESSAGES)

    assert blob.startswith(GZIP_PREFIX)
    assert is_compressed(blob)
    # A small payload may grow slightly; only the repetitive case is guaranteed to shrink.
    assert decode(blob) == MESSAGES


def test_repetitive_history_shrinks_a_lot() -> None:
    repeated = MESSAGES * 20

    assert len(encode(repeated)) < len(json.dumps(repeated)) / 3


def test_legacy_plain_array_is_still_readable() -> None:
    assert decode(MESSAGES) == MESSAGES


def test_missing_history_is_empty() -> None:
    assert decode(None) == []
    assert decode("") == []


def test_corrupt_payload_is_rejected() -> None:
    with pytest.raises(HistoryUnreadable):
        decode(GZIP_PREFIX + "not-base64!")


def test_unmarked_string_is_rejected() -> None:
    # A string without the marker is not a shape this codebase ever wrote.
    with pytest.raises(HistoryUnreadable):
        decode("[1, 2, 3]")


def test_unexpected_type_is_rejected() -> None:
    with pytest.raises(HistoryUnreadable):
        decode({"messages": []})


def test_payload_that_does_not_decode_to_a_list_is_rejected() -> None:
    import base64
    import zlib

    packed = zlib.compress(json.dumps({"not": "a list"}).encode())
    with pytest.raises(HistoryUnreadable, match="list"):
        decode(GZIP_PREFIX + base64.b64encode(packed).decode())
