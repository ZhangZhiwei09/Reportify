"""Report generation service (self-contained ECharts report)."""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.core.errors import Conflict, NotFound, ValidationFailed
from reportify.db.models import AnalysisTask, DatasetSnapshot, ReportRef
from reportify.db.repositories import reports as reports_repo
from reportify.modules.notifications.service import NotificationService
from reportify.modules.reports import renderer as renderer_mod
from reportify.modules.reports.diff import diff_schemas
from reportify.modules.reports.schemas import (
    ReportDiff,
    ReportRefView,
    ReportRevisionRead,
    ReportSchema,
)

MAX_CHAIN = 100
logger = logging.getLogger(__name__)


class ReportService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        reports_dir: Path,
        *,
        notifications: NotificationService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._reports_dir = Path(reports_dir)
        self._notifications = notifications

    @property
    def reports_dir(self) -> Path:
        return self._reports_dir

    async def generate(
        self,
        *,
        run_id: UUID,
        task_id: UUID,
        schema: ReportSchema,
    ) -> ReportRefView:
        refs = schema.lineage_refs()
        snapshots = await self._load_snapshots(refs)
        missing = sorted({str(ref) for ref in refs} - {str(s.id) for s in snapshots})
        if missing:
            raise ValidationFailed(
                "report references unknown dataset snapshots: " + ", ".join(missing)
            )

        report_id = uuid4()
        generated_at = datetime.now(UTC)
        lineage = build_lineage(schema, snapshots, generated_at)
        html = renderer_mod.render_report(
            report_id=str(report_id),
            title=schema.title,
            summary=schema.summary,
            sections=[section.model_dump(mode="json") for section in schema.sections],
            lineage=lineage,
            generated_at=generated_at,
            template_name=schema.template_name,
        )
        payload = html.encode("utf-8")
        path = self._write(report_id, payload)

        async with self._session_factory() as session:
            parent = await reports_repo.latest_for_task(session, task_id)
            version = 1 if parent is None else parent.version + 1
            report = await reports_repo.create_report(
                session,
                report_id=report_id,
                task_id=task_id,
                run_id=run_id,
                title=schema.title,
                storage_path=path.name,
                content_hash=hashlib.sha256(payload).hexdigest(),
                lineage=lineage,
                schema=schema.model_dump(mode="json"),
                version=version,
                parent_report_id=parent.id if parent is not None else None,
            )
            task = await session.get(AnalysisTask, task_id)
            if task is not None:
                task.report_ref_id = report.id
                await session.commit()

        await self._notify_generated(report, schema, task_id=task_id, run_id=run_id)
        return ReportRefView(
            **{
                "id": report.id,
                "task_id": report.task_id,
                "run_id": report.run_id,
                "title": report.title,
                "format": report.format,
                "storage_path": report.storage_path,
                "content_hash": report.content_hash,
                "status": report.status,
                "created_at": report.created_at,
                "lineage": report.lineage,
                "renderer": renderer_mod.RENDERER_ID,
                "version": report.version,
                "parent_report_id": report.parent_report_id,
            }
        )

    async def _notify_generated(
        self,
        report: ReportRef,
        schema: ReportSchema,
        *,
        task_id: UUID,
        run_id: UUID,
    ) -> None:
        if self._notifications is None:
            return
        try:
            await self._notifications.notify(
                kind="report_generated",
                level="info",
                title=f"报告已生成：{schema.title}",
                body=f"版本 v{report.version}",
                task_id=task_id,
                run_id=run_id,
                report_id=report.id,
                payload={
                    "version": report.version,
                    "renderer": renderer_mod.RENDERER_ID,
                },
            )
        except Exception:  # noqa: BLE001 - a notification must not fail generation
            logger.exception(
                "failed to record report notification",
                extra={"report_id": str(report.id)},
            )

    async def revisions(self, report_id: UUID) -> list[ReportRevisionRead]:
        """Walk ``parent_report_id`` up to the root; oldest version first."""
        async with self._session_factory() as session:
            report = await reports_repo.get_report(session, report_id)
            if report is None:
                raise NotFound(f"report not found: {report_id}")
            chain = await self._chain(session, report)
        return [
            ReportRevisionRead(
                id=item.id,
                version=item.version,
                title=item.title,
                run_id=item.run_id,
                content_hash=item.content_hash,
                created_at=item.created_at,
                rolled_back_from=self._rolled_back_from(item),
            )
            for item in chain
        ]

    async def _chain(self, session: AsyncSession, report: ReportRef) -> list[ReportRef]:
        """Oldest-first revision chain; bounded and cycle-safe."""
        chain: list[ReportRef] = []
        cursor: ReportRef | None = report
        seen: set[UUID] = set()
        while cursor is not None and len(chain) < MAX_CHAIN:
            if cursor.id in seen:
                break
            seen.add(cursor.id)
            chain.append(cursor)
            if cursor.parent_report_id is None:
                break
            cursor = await reports_repo.get_report(session, cursor.parent_report_id)
        chain.reverse()
        return chain

    @staticmethod
    def _rolled_back_from(report: ReportRef) -> int | None:
        marker = (report.lineage or {}).get("rollback")
        if not isinstance(marker, dict):
            return None
        source = marker.get("source_version")
        return int(source) if isinstance(source, int) else None

    async def rollback(self, report_id: UUID, *, version: int) -> ReportRefView:
        """Publish an older version as the new head (M25).

        The bytes are copied, not re-rendered: the new revision keeps the exact
        content (and hash) of the version it restores, while the chain records a
        new node whose parent is the previous head.
        """
        async with self._session_factory() as session:
            head = await reports_repo.get_report(session, report_id)
            if head is None:
                raise NotFound(f"report not found: {report_id}")
            if head.version == version:
                raise Conflict("report is already at this version")
            chain = await self._chain(session, head)
            target = next((item for item in chain if item.version == version), None)
            if target is None:
                raise NotFound(f"version {version} is not part of this report chain")

            payload = self.file_path(target).read_bytes()
            new_id = uuid4()
            path = self._write(new_id, payload)
            lineage = dict(target.lineage or {})
            lineage["rollback"] = {
                "source_report_id": str(target.id),
                "source_version": target.version,
                "restored_by": head.version,
            }
            report = await reports_repo.create_report(
                session,
                report_id=new_id,
                task_id=head.task_id,
                run_id=target.run_id,
                title=target.title,
                storage_path=path.name,
                content_hash=hashlib.sha256(payload).hexdigest(),
                lineage=lineage,
                schema=target.schema,
                version=head.version + 1,
                parent_report_id=head.id,
            )
            task = await session.get(AnalysisTask, head.task_id)
            if task is not None:
                task.report_ref_id = report.id
                await session.commit()

        await self._notify_rollback(report, source_version=version, task_id=head.task_id)
        return ReportRefView.model_validate(report)

    async def _notify_rollback(
        self,
        report: ReportRef,
        *,
        source_version: int,
        task_id: UUID,
    ) -> None:
        if self._notifications is None:
            return
        try:
            await self._notifications.notify(
                kind="report_generated",
                level="info",
                title=f"报告已回滚：{report.title}",
                body=f"恢复 v{source_version}，当前 v{report.version}",
                task_id=task_id,
                run_id=report.run_id,
                report_id=report.id,
                payload={
                    "version": report.version,
                    "rolled_back_from": source_version,
                    "renderer": renderer_mod.RENDERER_ID,
                },
            )
        except Exception:  # noqa: BLE001 - a notification must not fail the rollback
            logger.exception(
                "failed to record rollback notification",
                extra={"report_id": str(report.id)},
            )

    async def diff(self, report_id: UUID, *, against: UUID | None = None) -> ReportDiff:
        """Structured schema diff against the parent (or an explicit revision)."""
        async with self._session_factory() as session:
            target = await reports_repo.get_report(session, report_id)
            if target is None:
                raise NotFound(f"report not found: {report_id}")
            base_id = against if against is not None else target.parent_report_id
            if base_id is None:
                raise Conflict("report has no previous revision to compare")
            base = await reports_repo.get_report(session, base_id)
            if base is None:
                raise NotFound(f"report not found: {base_id}")
            if base.schema is None or target.schema is None:
                raise Conflict("stored report schema is missing; this revision cannot be diffed")
            return diff_schemas(
                base.schema,
                target.schema,
                base_version=base.version,
                target_version=target.version,
            )

    async def get(self, report_id: UUID) -> ReportRef:
        async with self._session_factory() as session:
            report = await reports_repo.get_report(session, report_id)
            if report is None:
                raise NotFound(f"report not found: {report_id}")
            return report

    async def list(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        query: str | None = None,
        status: str | None = None,
        task_id: UUID | None = None,
    ) -> list[ReportRef]:
        async with self._session_factory() as session:
            return list(
                await reports_repo.list_reports(
                    session,
                    limit=limit,
                    offset=offset,
                    query=query.strip() if query else None,
                    status=status,
                    task_id=task_id,
                )
            )

    def file_path(self, report: ReportRef) -> Path:
        """Resolve a stored path, refusing anything outside ``reports_dir``."""
        name = report.storage_path
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise NotFound("report path is not a plain file name")
        root = self._reports_dir.resolve()
        candidate = (root / name).resolve()
        if candidate.parent != root:
            raise NotFound("report path escapes reports directory")
        if not candidate.is_file():
            raise NotFound(f"report file is missing: {name}")
        return candidate

    async def _load_snapshots(self, refs: list[UUID]) -> list[DatasetSnapshot]:
        if not refs:
            return []
        async with self._session_factory() as session:
            rows = await session.execute(
                select(DatasetSnapshot).where(DatasetSnapshot.id.in_(refs))
            )
            return list(rows.scalars().all())

    def _write(self, report_id: UUID, payload: bytes) -> Path:
        root = self._reports_dir.resolve()
        root.mkdir(parents=True, exist_ok=True)
        target = root / f"{report_id}.html"
        tmp = target.with_suffix(".html.tmp")
        tmp.write_bytes(payload)
        os.replace(tmp, target)
        return target


def build_lineage(
    schema: ReportSchema,
    snapshots: list[DatasetSnapshot],
    generated_at: datetime,
) -> dict[str, Any]:
    """Describe exactly which data a report was built from (04 §7, 08 §6.5).

    M36 adds the snapshot summary — row/column counts, numeric ranges and
    cardinality — so the report can still be explained after the source data has
    moved on. Raw cell values are never part of it (see backlog B4).
    """
    ordered = sorted(snapshots, key=lambda item: str(item.id))
    return {
        "generated_at": generated_at.isoformat(),
        "renderer": renderer_mod.RENDERER_ID,
        "template_name": schema.template_name,
        "snapshot_ids": [str(item.id) for item in ordered],
        "data_source_ids": sorted({str(item.data_source_id) for item in ordered}),
        "snapshots": [
            {
                "id": str(item.id),
                "data_source_id": str(item.data_source_id),
                "purpose": item.purpose,
                "sql": item.sql,
                "params": item.params,
                "row_count": item.row_count,
                "columns": item.columns,
                "summary": item.summary or {},
                "filters": item.filters,
                "executed_at": item.created_at.isoformat(),
            }
            for item in ordered
        ],
    }
