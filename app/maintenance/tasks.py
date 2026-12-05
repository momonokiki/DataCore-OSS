# app/maintenance/tasks.py
"""
maintenance ジョブの Celery タスク (薄いラッパ)。

本体は各ジョブモジュール (link_check など) の普通の関数に置き、
ここでは駆動 (asyncio.run) と実行記録の開始・終了だけを行う。
手動で回す場合も、同じ本体の関数を直接呼べる。
"""

import asyncio
import logging
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.celery_app import celery_app
from app.infrastructure.db.session import AsyncSessionLocal
from app.maintenance import runs
from app.maintenance.link_check import run_link_check

logger = logging.getLogger("datacore.maintenance.tasks")


async def _execute(
    job_name: str,
    job: Callable[[AsyncSession], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """
    実行記録を残しながらジョブ本体を回す。

    記録用のセッションは本体用と分ける。本体が失敗しても、
    失敗したこと自体の記録は残すため。
    """
    async with AsyncSessionLocal() as record_session:
        run_id = await runs.start_job_run(record_session, job_name)

    try:
        async with AsyncSessionLocal() as session:
            summary = await job(session)
    except Exception as e:
        logger.exception("[Maintenance] job failed: %s", job_name)
        async with AsyncSessionLocal() as record_session:
            await runs.finish_job_run(
                record_session,
                run_id,
                "failed",
                error_message=str(e),
            )
        raise

    async with AsyncSessionLocal() as record_session:
        await runs.finish_job_run(
            record_session,
            run_id,
            "success",
            summary=summary,
        )
    return summary


@celery_app.task(name="maintenance.link_check", queue="maintenance")
def link_check_task() -> dict[str, Any]:
    """リンク確認 (存在確認 + 孤児検出)"""
    return asyncio.run(
        _execute(
            "link_check",
            lambda s: run_link_check(s, verify_hashes=False),
        )
    )


@celery_app.task(name="maintenance.link_check_hash", queue="maintenance")
def link_check_hash_task() -> dict[str, Any]:
    """リンク確認 (ハッシュ再計算を含む)"""
    return asyncio.run(
        _execute(
            "link_check_hash",
            lambda s: run_link_check(s, verify_hashes=True),
        )
    )
