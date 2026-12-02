from __future__ import annotations

from reportify.db.repositories import conversations as conversations_repo
from reportify.db.repositories import tasks as tasks_repo
from reportify.modules.runtime.context import ContextAssembler
from reportify.modules.workspace.loader import WorkspaceLoader


async def test_assembler_compresses_a_long_conversation(
    session_factory,
    workspace_root,
) -> None:
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(
            session, title="long history"
        )
        task = await tasks_repo.create_task(
            session,
            conversation_id=conversation.id,
            goal="总结历史",
        )
        for index in range(12):
            await conversations_repo.append_message(
                session,
                conversation.id,
                role="user",
                message_type="user_message",
                content=f"第{index}条" + "x" * 800,
                task_id=task.id,
            )
            await conversations_repo.append_message(
                session,
                conversation.id,
                role="assistant",
                message_type="assistant_message",
                content=f"回答{index}" + "y" * 800,
                task_id=task.id,
            )

    assembler = ContextAssembler(
        session_factory,
        history_char_budget=4_000,
        history_keep_recent=4,
        history_digest_chars=1_000,
    )
    bundle = await assembler.build(task, WorkspaceLoader(workspace_root).load())

    assert bundle.history_compressed is True
    assert bundle.history_messages == 4
    assert "会话历史摘要" in bundle.instructions
    # The newest dropped turn is summarised; the kept turns stay intact.
    assert "回答9" in bundle.instructions
    assert any("history compressed" in warning for warning in bundle.warnings)

    newest = bundle.message_history[-1]
    newest_text = " ".join(
        part.content for part in newest.parts if isinstance(part.content, str)
    )
    assert "回答11" in newest_text


async def test_short_history_is_not_compressed(session_factory, workspace_root) -> None:
    async with session_factory() as session:
        conversation = await conversations_repo.create_conversation(
            session, title="short history"
        )
        task = await tasks_repo.create_task(
            session,
            conversation_id=conversation.id,
            goal="简短对话",
        )
        await conversations_repo.append_message(
            session,
            conversation.id,
            role="user",
            message_type="user_message",
            content="只有一个问题",
            task_id=task.id,
        )

    assembler = ContextAssembler(session_factory, history_char_budget=10_000)
    bundle = await assembler.build(task, WorkspaceLoader(workspace_root).load())

    assert bundle.history_compressed is False
    assert bundle.history_messages == 1
    assert "会话历史摘要" not in bundle.instructions
