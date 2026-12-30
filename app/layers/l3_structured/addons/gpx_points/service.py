# app/layers/l3_structured/addons/gpx_points/service.py
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.models.l3_tools import L3Tool
from app.layers.l3_structured.addons.gpx_points.models import GpxPoint
from app.layers.l3_structured.addons.gpx_points.parser import extract_track_points

TOOL_NAME = "gpx_point_extractor"
TOOL_VERSION = "gpx_points_v1"


async def extract_gpx_points(
    session: AsyncSession,
    file_hash: str,
    file_bytes: bytes,
) -> dict:
    """
    GPXの全トラックポイントをL3テーブルへ保存する。

    同じ file_hash + tool の点が既にある場合は再処理しない。
    滞在のような解釈は行わず、点そのものを残す。
    """
    base = {"file_hash": file_hash}

    try:
        async with session.begin():
            tool = (await session.execute(
                select(L3Tool).where(L3Tool.name == TOOL_NAME)
            )).scalar_one_or_none()

            if tool is None:
                raise ValueError(f"Tool '{TOOL_NAME}' is not registered; run setup script first")

            if not tool.is_active:
                return {**base, "status": "skipped", "reason": "tool_disabled"}

            if tool.prompt_version != TOOL_VERSION:
                raise ValueError(f"Tool version mismatch for {TOOL_NAME}")

            tool_id = tool.id

            existing_id = (await session.execute(
                select(GpxPoint.id)
                .where(
                    GpxPoint.file_hash == file_hash,
                    GpxPoint.tool_id == tool_id,
                )
                .limit(1)
            )).scalar_one_or_none()
            if existing_id is not None:
                return {**base, "status": "already_exists"}

        points = extract_track_points(file_bytes)
        if not points:
            return {**base, "status": "skipped", "reason": "no_track_points"}

        async with session.begin():
            for index, point in enumerate(points):
                session.add(GpxPoint(
                    id=uuid.uuid4(),
                    file_hash=file_hash,
                    tool_id=tool_id,
                    point_index=index,
                    recorded_at=point.time,
                    latitude=point.latitude,
                    longitude=point.longitude,
                ))

        return {
            **base,
            "status": "success",
            "point_count": len(points),
        }

    except Exception:
        await session.rollback()
        raise
