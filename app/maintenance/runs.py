# app/maintenance/runs.py
"""
実行記録の開始・終了を扱う小さなヘルパ。

記録はジョブ本体とは別のセッションで書く。本体の処理が失敗しても、
「いつ・何が・どう終わったか」の記録自体は残すため。
"""

import uuid
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.maintenance.models import MaintenanceJobRun


def _now() -> datetime:
    return datetime.now(ZoneInfo(settings.TIMEZONE))


async def start_job_run(
    session: AsyncSession,
    job_name: str,
) -> uuid.UUID:
    """実行開始を記録し、実行記録のIDを返す"""
    run = MaintenanceJobRun(
        job_name=job_name,
        status="running",
        started_at=_now(),
    )
    session.add(run)
    await session.commit()
    return run.id


async def finish_job_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    status: str,
    summary: Optional[dict[str, Any]] = None,
    error_message: Optional[str] = None,
) -> None:
    """実行終了 (成否と要約) を記録する"""
    run = await session.get(MaintenanceJobRun, run_id)
    if run is None:
        return

    run.status = status
    run.finished_at = _now()
    run.summary = summary
    run.error_message = error_message
    await session.commit()
