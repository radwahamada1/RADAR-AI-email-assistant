from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session
from app.services.health_service import check_readiness

router = APIRouter(prefix="/health", tags=["health"])


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, bool]


@router.get("", response_model=LivenessResponse)
async def liveness() -> LivenessResponse:
    """Process is up. Does not touch dependencies (used by container liveness probes)."""
    return LivenessResponse()


@router.get(
    "/ready", response_model=ReadinessResponse, responses={503: {"model": ReadinessResponse}}
)
async def readiness(session: Annotated[AsyncSession, Depends(get_session)]) -> JSONResponse:
    """Database reachable and migrated to the revision this build expects.

    Revision ids are deliberately not exposed (no unauthenticated version fingerprinting).
    """
    report = await check_readiness(session)
    body = ReadinessResponse(
        status="ready" if report.ready else "not_ready",
        checks={"database": report.database, "migrations": report.migrations},
    )
    return JSONResponse(body.model_dump(), status_code=200 if report.ready else 503)
