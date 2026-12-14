"""タイムラプス表示用データの取得。

滞在は addon_l3_gpx_stays をそのまま読み、決済は
同じフォルダの payments.sql（名前付き SQL）を実行して返す。
解釈は SQL の文章としてだけ置き、結果は保存しない。
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session

logger = logging.getLogger("datacore.pages.timelapse")

router = APIRouter(prefix="/api/v1/addon-app/timelapse", tags=["addon_app_timelapse"])

PAYMENTS_SQL_PATH = Path(__file__).resolve().parent / "payments.sql"

STAYS_SQL = """
SELECT started_at, ended_at, latitude, longitude
FROM addon_l3_gpx_stays
ORDER BY started_at
"""


@router.get("/data")
async def get_timelapse_data(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """滞在（全件）と決済（日時が取れたもの）を JSON で返す。"""
    stays_result = await session.execute(text(STAYS_SQL))
    stays = [
        {
            "started_at": row.started_at.isoformat(),
            "ended_at": row.ended_at.isoformat(),
            "latitude": row.latitude,
            "longitude": row.longitude,
        }
        for row in stays_result
    ]

    payments_sql = PAYMENTS_SQL_PATH.read_text(encoding="utf-8")
    payments_result = await session.execute(text(payments_sql))
    payments = [
        {
            "transaction_at": row.transaction_at.isoformat(),
            "total_amount": row.total_amount,
            "total_line_text": row.total_line_text,
            "latitude": row.latitude,
            "longitude": row.longitude,
        }
        for row in payments_result
    ]

    # 個人データなので共有キャッシュには置かせない。
    # ブラウザ側の保持は許すが、使う前に毎回確認させる。
    response.headers["Cache-Control"] = "private, no-cache"

    return {"stays": stays, "payments": payments}
