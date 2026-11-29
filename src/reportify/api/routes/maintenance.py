"""Maintenance routes (M12): manual retention run."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from reportify.api.deps import get_maintenance_service, require_auth
from reportify.modules.maintenance.service import MaintenanceService

router = APIRouter(
    prefix="/api/v1/maintenance",
    tags=["maintenance"],
    dependencies=[Depends(require_auth)],
)


@router.post("/run")
async def run_maintenance(
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> dict[str, int]:
    """Purge expired rows now; returns per-table counts (08 §9)."""
    return await service.run_once()
