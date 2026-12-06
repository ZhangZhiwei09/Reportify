"""Compressed storage for run message history (M40, backlog B3).

``task_run.history_blob`` holds the full model message list for a run so a run can be
resumed after an approval. The list repeats prompt fragments and tool schemas, so
JSON compresses by roughly an order of magnitude; storing it gzip+base64 keeps the
column a plain JSON string (no migration) while cutting the table's growth rate.

Rows written before this change are still plain JSON arrays and keep working — the
decoder accepts both shapes.
"""

from __future__ import annotations

import base64
import json
import zlib
from typing import Any

GZIP_PREFIX = "gzip:"
COMPRESS_LEVEL = 6


class HistoryUnreadable(ValueError):
    """Raised when a stored blob is neither a legacy array nor valid gzip payload."""


def encode(messages: list[Any]) -> str:
    """Compact JSON → gzip → base64, with a prefix that marks the format."""
    raw = json.dumps(messages, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    packed = zlib.compress(raw, COMPRESS_LEVEL)
    return GZIP_PREFIX + base64.b64encode(packed).decode("ascii")


def decode(blob: Any) -> list[Any]:
    """Return the message list from either shape; ``None`` means "no history"."""
    if blob is None:
        return []
    if isinstance(blob, list):
        return blob
    if isinstance(blob, str):
        if not blob:
            return []
        if not blob.startswith(GZIP_PREFIX):
            raise HistoryUnreadable("history blob is a string without the gzip marker")
        try:
            packed = base64.b64decode(blob[len(GZIP_PREFIX) :], validate=True)
            raw = zlib.decompress(packed)
            data = json.loads(raw)
        except (ValueError, zlib.error) as exc:
            raise HistoryUnreadable(f"history blob is corrupt: {exc}") from exc
        if not isinstance(data, list):
            raise HistoryUnreadable("history blob does not decode to a list")
        return data
    raise HistoryUnreadable(f"unexpected history blob type: {type(blob).__name__}")


def is_compressed(blob: Any) -> bool:
    return isinstance(blob, str) and blob.startswith(GZIP_PREFIX)
