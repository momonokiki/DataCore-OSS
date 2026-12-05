# app/api/maintenance_status.py
"""
maintenance ジョブの状態集計。

WebUI の「管理」画面向けに、ジョブごとの最新実行・状態・次回予定を
1つの形にまとめて返す。ジョブの対応表 (JOB_DEFINITIONS) が、
job_name・表示名・タスク名・beat_schedule のエントリ名の対応の置き場。
新しい周期ジョブが増えたら、ここに行を足すだけで画面に並ぶ。
"""

import logging
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.celery_app import celery_app
from app.core.config import settings
from app.maintenance.models import MaintenanceJobRun

logger = logging.getLogger("datacore.maintenance")


# ============================================================
# ジョブ対応表
# ============================================================
# job_name:       実行記録 (maintenance_job_runs.job_name) の値
# display_name:   画面表示名
# task_name:      Celery タスク名
# schedule_entry: celery_app.conf.beat_schedule のエントリ名
JOB_DEFINITIONS = [
    {
        "job_name": "link_check",
        "display_name": "L1保存リンク確認",
        "task_name": "maintenance.link_check",
        "schedule_entry": "maintenance-link-check-daily",
    },
    {
        "job_name": "link_check_hash",
        "display_name": "L1保存リンク確認 (ハッシュ再計算)",
        "task_name": "maintenance.link_check_hash",
        "schedule_entry": "maintenance-link-check-hash-weekly",
    },
]

# 要約 (summary) の中で「異常」として数えるキー
# (link_check の要約形式。ジョブが増えたら、その要約のキーに合わせて足す)
ANOMALY_COUNT_KEYS = ("missing_count", "hash_mismatch_count", "orphan_count")


def find_job_definition(job_name: str) -> Optional[dict]:
    """対応表からジョブ定義を引く。無ければ None。"""
    for definition in JOB_DEFINITIONS:
        if definition["job_name"] == job_name:
            return definition
    return None


def count_anomalies(summary: Optional[dict]) -> int:
    """要約 dict から異常件数の合計を返す (キーが無ければ 0)。"""
    if not summary:
        return 0
    total = 0
    for key in ANOMALY_COUNT_KEYS:
        value = summary.get(key)
        if isinstance(value, int):
            total += value
    return total


def derive_status(last_run: Optional[MaintenanceJobRun], anomaly_count: int) -> str:
    """
    最新の実行記録から画面表示用の状態を決める。

    never_run: 実行記録がまだ無い
    running:   最新の実行が実行中
    failed:    最新の実行が失敗
    anomaly:   成功したが異常が1件以上ある
    ok:        成功して異常なし
    """
    if last_run is None:
        return "never_run"
    if last_run.status == "running":
        return "running"
    if last_run.status == "failed":
        return "failed"
    return "anomaly" if anomaly_count > 0 else "ok"


def estimate_next_run(
    schedule_entry: str, anchor: datetime, now: datetime
) -> Optional[datetime]:
    """
    beat_schedule の crontab から、anchor の次の発火時刻を返す。

    anchor には最新の実行の開始時刻を渡す。beat が止まると anchor が
    更新されなくなるため、戻り値は過去に取り残される。それによって
    「確認自体が止まっている」ことが画面から分かる。

    celery の crontab.remaining_estimate(anchor) は
    「anchor の次の発火時刻 − 現在時刻」を返す (実測で確認済み)。
    そのため anchor ではなく now に足すのが正しい。
    また anchor はアプリのタイムゾーンに変換してから渡す
    (UTC のまま渡すと celery 側で誤って解釈される。実測で確認済み)。
    """
    entry = celery_app.conf.beat_schedule.get(schedule_entry)
    if not entry:
        return None
    schedule = entry.get("schedule")
    if schedule is None:
        return None
    tz = ZoneInfo(settings.TIMEZONE)
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=tz)
    try:
        remaining: timedelta = schedule.remaining_estimate(anchor.astimezone(tz))
    except Exception:
        logger.exception("次回予定の計算に失敗しました: %s", schedule_entry)
        return None
    return now + remaining


async def get_latest_run(
    session: AsyncSession, job_name: str
) -> Optional[MaintenanceJobRun]:
    """ジョブの最新の実行記録を1件返す。"""
    result = await session.execute(
        select(MaintenanceJobRun)
        .where(MaintenanceJobRun.job_name == job_name)
        .order_by(MaintenanceJobRun.started_at.desc())
        .limit(1)
    )
    return result.scalars().first()


async def get_maintenance_status(session: AsyncSession) -> dict:
    """全ジョブの状態を API 用の形で返す。"""
    now = datetime.now(ZoneInfo(settings.TIMEZONE))
    jobs = []
    for definition in JOB_DEFINITIONS:
        last_run = await get_latest_run(session, definition["job_name"])
        summary = last_run.summary if last_run else None
        anomaly_count = count_anomalies(summary)
        # 次回予定のアンカーは最新の実行の開始時刻。
        # 実行記録が無いジョブは現在時刻から見た次の発火を出す。
        anchor = last_run.started_at if last_run else now
        jobs.append(
            {
                "job_name": definition["job_name"],
                "display_name": definition["display_name"],
                "task_name": definition["task_name"],
                "status": derive_status(last_run, anomaly_count),
                "is_running": bool(last_run and last_run.status == "running"),
                "anomaly_count": anomaly_count,
                "last_run": (
                    {
                        "status": last_run.status,
                        "started_at": last_run.started_at,
                        "finished_at": last_run.finished_at,
                        "summary": summary,
                        "error_message": last_run.error_message,
                    }
                    if last_run
                    else None
                ),
                "next_run_at": estimate_next_run(
                    definition["schedule_entry"], anchor, now
                ),
            }
        )
    return {"jobs": jobs, "checked_at": now}
