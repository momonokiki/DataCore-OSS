"""ハッシュで原本ファイルを引く共通API。

画像は preview=1 で幅1080の縮小版、無ければ原本を返す。
URL がハッシュそのもので中身が変わらないため、ブラウザに
長くキャッシュさせる。読み側アドオンはこの口を共通に使う。
"""

import io
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.infrastructure.storage import LocalStorageAdapter

router = APIRouter(prefix="/api/v1/files", tags=["files"])

HASH_RE = re.compile(r"^[0-9a-f]{64}$")
MIME_SQL = "SELECT mime_type FROM l1_files WHERE file_hash = :file_hash"


def _make_preview(content: bytes, max_width: int = 1080) -> bytes:
    """幅 max_width へ縮小した JPEG を作る。原本は変えない。"""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(content)) as image:
        image = ImageOps.exif_transpose(image)
        if image.width > max_width:
            height = round(image.height * max_width / image.width)
            image = image.resize((max_width, height), Image.LANCZOS)
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=80)
        return out.getvalue()


@router.get("/{file_hash}/image")
async def get_image(
    file_hash: str,
    request: Request,
    preview: bool = False,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    if not HASH_RE.match(file_hash):
        raise HTTPException(status_code=404, detail="not found")
    etag = f'"{file_hash}-{"preview" if preview else "original"}"'
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "ETag": etag,
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    mime_row = (
        await session.execute(text(MIME_SQL), {"file_hash": file_hash})
    ).first()
    if mime_row is None or not (mime_row.mime_type or "").startswith("image/"):
        raise HTTPException(status_code=404, detail="not found")
    content = await LocalStorageAdapter().load(file_hash)
    if content is None:
        raise HTTPException(status_code=404, detail="not found")
    if preview:
        try:
            content = await run_in_threadpool(_make_preview, content)
        except Exception:
            pass  # 縮小に失敗したら原本を返す
        else:
            return Response(content=content, media_type="image/jpeg", headers=headers)
    return Response(content=content, media_type=mime_row.mime_type, headers=headers)
