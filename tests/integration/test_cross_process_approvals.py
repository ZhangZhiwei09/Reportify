from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from uuid import UUID

from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from reportify.bootstrap import build_services, close_services
from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.mcp.schemas import GrantRequest, MCPServerCreate
from reportify.modules.runtime.schemas import RunRequest
from tests.support import scripted_model, text_step, tool_step

WAITING = "waiting_approval"
TERMINAL = {"succeeded", "failed", "cancelled", "timed_out"}


async def _seed(session_factory):
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(
            session, title="cross-process"
        )
        task = await tasks_repo.create_task(
            session, conversation_id=conversation.id, goal="cross process"
        )
        message = await conversations_repo.append_message(
            session,
            conversation.id,
            role="user",
            message_type="user_message",
            content="cross process",
            task_id=task.id,
        )
    return conversation, task, message


async def _status(session_factory, run_id: UUID) -> str:
    async with session_factory() as session:
        run = await tasks_repo.get_run(session, run_id)
    return run.status if run is not None else "missing"


async def _wait_status(
    session_factory,
    run_id: UUID,
    status: str,
    wait_seconds: float = 20.0,
):
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if await _status(session_factory, run_id) == status:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(
        f"run {run_id} never reached {status}; last={await _status(session_factory, run_id)}"
    )


async def test_decide_hands_the_resume_back_to_the_queue(
    settings,
    session_factory,
) -> None:
    resumed: list[UUID] = []

    async def _resume(run_id: UUID) -> None:
        resumed.append(run_id)

    services = await build_services(
        settings,
        model=scripted_model([]),
        resume_launcher=_resume,
    )
    try:
        _conversation, task, _message = await _seed(session_factory)
        async with session_factory() as session:
            run = await tasks_repo.create_run(
                session,
                task_id=task.id,
                conversation_id=task.conversation_id,
                model_name="scripted",
            )
            run.status = WAITING
            run.history_blob = []
            run.pending_approvals = [
                {
                    "approval_id": "approval-1",
                    "tool_call_id": "call-1",
                    "tool_name": "echo",
                    "args_redacted": {},
                    "risk": "destructive",
                    "decision": "pending",
                    "created_at": datetime.now(UTC).isoformat(),
                }
            ]
            await session.commit()

        result = await services.runtime.decide(
            run.id,
            "approval-1",
            approved=False,
        )

        assert result["status"] == "resuming"
        assert resumed == [run.id]
        # The API process must not execute the resume itself.
        assert run.id not in services.runtime._tasks  # noqa: SLF001
    finally:
        await close_services(services)


async def test_worker_resume_executes_with_denied_tools(
    settings,
    session_factory,
    fake_mcp,
) -> None:
    from reportify.modules.tools.naming import mcp_model_name

    slug = f"resume-{int(time.time() * 1000)}"
    model_name = mcp_model_name(slug, "echo")
    services = await build_services(
        settings,
        model=scripted_model(
            [tool_step(model_name, {"text": "hi"}), text_step("已处理。")]
        ),
    )
    try:
        await services.tool_registry.sync_builtins()
        server = await services.mcp_hub.create(
            MCPServerCreate(name=slug, slug=slug, url=fake_mcp.url)
        )
        await services.mcp_hub.discover(server.id)
        tools = await services.mcp_hub.list_tools(server.id)
        echo = next(tool for tool in tools if tool.model_name.endswith("echo"))
        await services.mcp_hub.set_grant(
            echo.id,
            GrantRequest(
                allowed=True,
                risk_level="destructive",
                risk_acknowledged=True,
            ),
        )

        _conversation, task, message = await _seed(session_factory)
        run_id = await services.runtime.start(
            RunRequest(
                conversation_id=task.conversation_id,
                task_id=task.id,
                user_message_id=message.id,
            )
        )
        await _wait_status(session_factory, run_id, WAITING)

        async with session_factory() as session:
            run = await tasks_repo.get_run(session, run_id)
            approval_id = run.pending_approvals[0]["approval_id"]
            await tasks_repo.record_approval_decision(
                session,
                run_id,
                approval_id,
                approved=False,
            )

        outcome = await services.runtime.resume(run_id)

        assert outcome.status == "succeeded"
        assert fake_mcp.calls == []
    finally:
        await close_services(services)


def _slow_model() -> FunctionModel:
    async def _stream(messages, info):  # noqa: ANN001
        await asyncio.sleep(5)
        yield "done"

    def _function(messages, info):  # noqa: ANN001
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(_function, stream_function=_stream)


async def test_worker_polls_cancel_requested_at(
    settings,
    session_factory,
) -> None:
    fast = settings.model_copy(update={"cancel_poll_seconds": 0.1})
    services = await build_services(
        fast,
        model=_slow_model(),
        poll_cancel=True,
    )
    try:
        _conversation, task, message = await _seed(session_factory)
        run_id = await services.runtime.start(
            RunRequest(
                conversation_id=task.conversation_id,
                task_id=task.id,
                user_message_id=message.id,
            )
        )
        await _wait_status(session_factory, run_id, "running")

        async with session_factory() as session:
            await tasks_repo.request_cancel(session, run_id)

        outcome = await services.runtime.wait(run_id, wait_seconds=20)

        assert outcome.status == "cancelled"
    finally:
        await close_services(services)
