# app/layers/l3_structured/addons/gpx_points/tasks.py
import asyncio

from app.celery_app import celery_app
from app.infrastructure.db.session import AsyncSessionLocal
from app.infrastructure.storage import LocalStorageAdapter
from app.layers.l3_structured.addons.gpx_points.service import extract_gpx_points


@celery_app.task(
    name="tasks.extract_gpx_points",
    queue="parse_tasks",
)
def extract_gpx_points_task(file_hash: str) -> dict:
    """
    GPX専用ルート。
    L1ストレージからGPXファイルを直接ロードし、
    全点をL3ドメインテーブルへ保存する。
    パイプラインの自動選択は行わず、利用者が明示的に起動する。
    """
    print(
        "[Celery Worker] GPX Point Extraction Task "
        f"triggered for hash: {file_hash}"
    )

    storage = LocalStorageAdapter()

    async def fetch_and_extract():
        file_bytes = await storage.load(str(file_hash))

        if not file_bytes:
            return {
                "file_hash": file_hash,
                "status": "skipped",
                "reason": "l1_binary_not_found",
            }

        async with AsyncSessionLocal() as session:
            return await extract_gpx_points(
                session=session,
                file_hash=str(file_hash),
                file_bytes=file_bytes,
            )

    try:
        result = asyncio.run(fetch_and_extract())

        print(
            "[Celery Worker] GPX Point Task completed. "
            f"Output: {result}"
        )

        return result

    except Exception as e:
        print(
            "[Celery Worker] Fatal error in GPX Point Task: "
            f"{str(e)}"
        )
        raise
