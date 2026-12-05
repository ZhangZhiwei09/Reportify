"""Concurrent ``sync_builtins`` must be atomic (M21).

Every worker and the API run this on boot. While the repository used
select-then-insert, two processes starting together hit ``uq_tool_definition_name``
and one of them died; this pins the ``ON CONFLICT`` behaviour.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import text

from reportify.modules.tools.registry import BUILTIN_SPECS, ToolRegistry


async def test_concurrent_sync_builtins_creates_each_row_once(session_factory) -> None:
    async with session_factory() as session:
        await session.execute(text("DELETE FROM tool_call_audit"))
        await session.execute(text("DELETE FROM tool_grant"))
        await session.execute(text("DELETE FROM tool_definition"))
        await session.commit()

    registries = [ToolRegistry(session_factory) for _ in range(3)]
    counts = await asyncio.gather(*(registry.sync_builtins() for registry in registries))

    assert counts == [len(BUILTIN_SPECS)] * 3

    async with session_factory() as session:
        definitions = (
            await session.execute(text("SELECT count(*) FROM tool_definition"))
        ).scalar_one()
        grants = (await session.execute(text("SELECT count(*) FROM tool_grant"))).scalar_one()
        duplicates = (
            (
                await session.execute(
                    text("SELECT name FROM tool_definition GROUP BY name HAVING count(*) > 1")
                )
            )
            .scalars()
            .all()
        )

    assert definitions == len(BUILTIN_SPECS)
    assert grants == len(BUILTIN_SPECS)
    assert list(duplicates) == []
