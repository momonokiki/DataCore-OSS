# app/api/routes/maintenance.py

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.maintenance_status import (
    find_job_definition,
    get_latest_run,
    get_maintenance_status,
)
from app.api.routes.auth import get_current_user_id
from app.celery_app import celery_app
from app.infrastructure.db.session import get_db_session

# ロガーの初期化
logger = logging.getLogger("datacore.maintenance")

router = APIRouter(
    prefix="/api/v1/maintenance",
    tags=["maintenance"],
)


# ============================================================
# Response Schemas
# ============================================================

class JobLastRun(BaseModel):
    status: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    summary: Optional[dict] = None
    error_message: Optional[str] = None


class JobStatus(BaseModel):
    job_name: str
    display_name: str
    task_name: str
    # ok / anomaly / failed / running / never_run
    status: str
    is_running: bool
    anomaly_count: int
    last_run: Optional[JobLastRun] = None
    next_run_at: Optional[datetime] = None


class MaintenanceStatusResponse(BaseModel):
    jobs: list[JobStatus] = []
    checked_at: datetime


class JobRunResponse(BaseModel):
    job_name: str
    task_id: str


# ============================================================
# GET /api/v1/maintenance/status
# ============================================================

@router.get(
    "/status",
    response_model=MaintenanceStatusResponse,
)
async def get_status(
    session: AsyncSession = Depends(get_db_session),
    user_id: str = Depends(get_current_user_id),
):
    """
    周期ジョブの状態一覧を取得する (読み取り専用)。

    ジョブごとに、最新の実行記録から決めた状態・異常件数・最終実行と、
    beat_schedule から計算した次回予定時刻を返す。
    """
    return await get_maintenance_status(session)


# ============================================================
# POST /api/v1/maintenance/jobs/{job_name}/run
# ============================================================

@router.post(
    "/jobs/{job_name}/run",
    response_model=JobRunResponse,
    status_code=202,
)
async def run_job(
    job_name: str,
    session: AsyncSession = Depends(get_db_session),
    user_id: str = Depends(get_current_user_id),
):
    """
    周期ジョブを手動で1回投入する。

    対応表 (app/api/maintenance_status.py) にあるジョブだけを受け付け、
    未知のジョブは 404。既に実行中のジョブは 409 で二重投入を防ぐ。
    実行は maintenance ワーカーが担当し、結果は実行記録に残る。
    """
    definition = find_job_definition(job_name)
    if definition is None:
        raise HTTPException(
            status_code=404,
            detail=f"未知のジョブです: {job_name}",
        )

    last_run = await get_latest_run(session, job_name)
    if last_run is not None and last_run.status == "running":
        raise HTTPException(
            status_code=409,
            detail=f"実行中です: {job_name}",
        )

    result = celery_app.send_task(definition["task_name"], queue="maintenance")
    logger.info("手動投入: job=%s task_id=%s", job_name, result.id)
    return {"job_name": job_name, "task_id": result.id}
