"""レシート確認ページ用データの取得。

画像・OCR結果・突合結果を一緒に出し、どう直すかを決めるための
確認専用アドオン。判定や修正は書き込まない（読むだけ）。

突合は同じフォルダの review.sql（名前付き SQL）を実行して返す。
解釈は SQL の文章としてだけ置き、結果は保存しない。

画像をハッシュで引く口は当面この束の中に置く。2つ目の使い手が
出たら common へ上げる。
"""

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.infrastructure.storage import LocalStorageAdapter

router = APIRouter(
    prefix="/api/v1/addon-app/receipt-review", tags=["addon_app_receipt_review"]
)

REVIEW_SQL_PATH = Path(__file__).resolve().parent / "review.sql"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")

LINES_SQL = """
SELECT l.line_index, l.line_text,
       COALESCE(
         (SELECT string_agg(s.label || ':' || s.span_text, ' / '
                            ORDER BY s.span_index)
          FROM addon_l3_receipt_classify_exp_spans s
          WHERE s.line_id = l.id),
         ''
       ) AS spans
FROM addon_l3_receipt_classify_exp_lines l
JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
WHERE r.file_hash = :file_hash
ORDER BY l.line_index
"""

MIME_SQL = "SELECT mime_type FROM l1_files WHERE file_hash = :file_hash"

# OCR 全文に検索語を含むレシートを引く（店名検索など、レシート単位）。
SEARCH_SQL = """
SELECT DISTINCT r.file_hash
FROM addon_l3_receipt_classify_exp_lines l
JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
WHERE l.line_text LIKE '%' || :q || '%'
LIMIT 500
"""


def _check_hash(file_hash: str) -> None:
    if not HASH_RE.match(file_hash):
        raise HTTPException(status_code=404, detail="not found")


@router.get("/list")
async def get_review_list(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """全レシートの突合状態を JSON で返す。"""
    sql = REVIEW_SQL_PATH.read_text(encoding="utf-8")
    result = await session.execute(text(sql))
    items = [
        {
            "file_hash": row.file_hash,
            "transaction_at": row.transaction_at.isoformat()
            if row.transaction_at
            else None,
            "total_amount": row.total_amount,
            "receipt_total": row.receipt_total,
            "payment_amount": row.payment_amount,
            "payment_line": row.payment_line,
            "status": row.status,
            "original_filename": row.original_filename,
            "same_day_jcb": row.same_day_jcb,
        }
        for row in result
    ]
    response.headers["Cache-Control"] = "private, no-cache"
    return {"items": items}


@router.get("/detail/{file_hash}")
async def get_review_detail(
    file_hash: str,
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """1枚分の OCR 行とラベルを JSON で返す。"""
    _check_hash(file_hash)
    result = await session.execute(text(LINES_SQL), {"file_hash": file_hash})
    lines = [
        {"line_index": row.line_index, "line_text": row.line_text, "spans": row.spans}
        for row in result
    ]
    response.headers["Cache-Control"] = "private, no-cache"
    return {"file_hash": file_hash, "lines": lines}


@router.get("/search")
async def search_receipts(
    q: str,
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """OCR 全文に検索語を含むレシートの file_hash 一覧を返す。"""
    if not q.strip():
        return {"file_hashes": []}
    result = await session.execute(text(SEARCH_SQL), {"q": q.strip()})
    response.headers["Cache-Control"] = "private, no-cache"
    return {"file_hashes": [row.file_hash for row in result]}


@router.get("/image/{file_hash}")
async def get_receipt_image(
    file_hash: str,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """L1 の原本画像をハッシュで返す。"""
    _check_hash(file_hash)
    mime_row = (
        await session.execute(text(MIME_SQL), {"file_hash": file_hash})
    ).first()
    if mime_row is None or not (mime_row.mime_type or "").startswith("image/"):
        raise HTTPException(status_code=404, detail="not found")
    content = await LocalStorageAdapter().load(file_hash)
    if content is None:
        raise HTTPException(status_code=404, detail="not found")
    return Response(
        content=content,
        media_type=mime_row.mime_type,
        headers={"Cache-Control": "private, no-cache"},
    )
