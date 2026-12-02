# app/api/routes/uploads.py

import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.layers.l1_raw.upload_history import get_last_upload_summary

# ロガーの初期化
logger = logging.getLogger("datacore.uploads")

router = APIRouter(
    prefix="/api/v1/uploads",
    tags=["uploads"],
)


# ============================================================
# Response Schemas
# ============================================================

class AddonLastUpload(BaseModel):
    addon_name: str
    display_name: str
    last_uploaded_at: datetime | None = None
    last_upload_date: date | None = None
    latest_file_name: str | None = None
    files_on_last_day: list[str] = []


class LastUploadSummaryResponse(BaseModel):
    overall_last_uploaded_at: datetime | None = None
    addons: list[AddonLastUpload] = []


# ============================================================
# GET /api/v1/uploads/last
# ============================================================

@router.get(
    "/last",
    response_model=LastUploadSummaryResponse,
)
async def get_last_uploads(
    session: AsyncSession = Depends(get_db_session),
    user_id: str = Depends(get_current_user_id),
):
    """
    ログインユーザーの最終アップロード日時を取得する (読み取り専用)。

    全体の最終アップロード日時に加えて、有効なL3アドオンごとに、
    そのアドオンに登録されているファイルの最終アップロード日と、
    その日にアップロードされたファイル名の一覧を返す。
    元データはL1のアップロード履歴 (l1_file_uploads)。
    """
    return await get_last_upload_summary(session, user_id)
