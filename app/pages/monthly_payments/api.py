"""今月の決済（ニアリアルタイム）ページ用データの取得と記録。

レシートだけを材料に、今月の執行済み金額と目標値、今年のボーナス
決済分、各決済の一覧を返す。明細突合は含まない（月締めは別）。
集計は仮の値で、抽出不足の枚数を一緒に出す。

画像をハッシュで引く口はレシート確認と同じく当面この束の中に置く。
"""

import io
import re
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.infrastructure.storage import LocalStorageAdapter
from app.pages.monthly_payments.models import BonusMark, BudgetTarget, ManualEntry

router = APIRouter(
    prefix="/api/v1/addon-app/monthly-payments",
    tags=["addon_app_monthly_payments"],
)

AGGREGATE_SQL_PATH = Path(__file__).resolve().parent / "aggregate.sql"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")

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


class TargetIn(BaseModel):
    month: str
    target_amount: int
    note: str | None = None


class ManualIn(BaseModel):
    paid_at: datetime
    amount: int
    note: str | None = None
    is_bonus: bool = False
    file_hash: str | None = None


def _check_hash(file_hash: str) -> None:
    if not HASH_RE.match(file_hash):
        raise HTTPException(status_code=404, detail="not found")


def _parse_month(month: str | None) -> date:
    if month:
        m = MONTH_RE.match(month)
        if not m:
            raise HTTPException(status_code=422, detail="month must be YYYY-MM")
        return date(int(m.group(1)), int(m.group(2)), 1)
    now = datetime.now(timezone.utc).astimezone()
    return date(now.year, now.month, 1)


def _next_month(month: date) -> date:
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return date(month.year, month.month + 1, 1)


@router.get("/summary")
async def get_summary(
    response: Response,
    month: str | None = None,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """今月の執行済み・目標・今年のボーナス分・決済一覧を返す。"""
    month_start = _parse_month(month)
    month_end = _next_month(month_start)

    sql = AGGREGATE_SQL_PATH.read_text(encoding="utf-8")
    rows = list(await session.execute(text(sql)))

    manual_rows = (
        await session.execute(select(ManualEntry).order_by(ManualEntry.paid_at))
    ).scalars().all()
    # ハッシュの付いた手入力があるレシートは抽出結果を外し、手入力を優先する。
    overridden = {e.file_hash for e in manual_rows if e.file_hash}

    items = []
    unextracted_items = []
    executed = 0
    bonus_year_total = 0
    bonus_unknown_date = 0
    unextracted = 0
    for row in rows:
        if row.file_hash in overridden:
            continue
        at = row.transaction_at  # JST の壁時計（naive）
        amount = row.total_amount
        if at is not None and at.year == month_start.year and row.is_bonus:
            if amount is not None:
                bonus_year_total += amount
        if at is None or amount is None:
            # 日時が取れない分は月へ割り当てられないため枚数だけ数える。
            # 金額だけ取れない分は、その月の分として数える。
            if at is None or month_start <= at.date() < month_end:
                unextracted += 1
                unextracted_items.append(
                    {
                        "file_hash": row.file_hash,
                        "paid_at": at.isoformat() if at else None,
                        "amount": amount,
                        "first_line": row.first_line,
                    }
                )
            continue
        if not (month_start <= at.date() < month_end):
            continue
        if not row.is_bonus:
            executed += amount
        items.append(
            {
                "kind": "receipt",
                "file_hash": row.file_hash,
                "paid_at": at.isoformat(),
                "amount": amount,
                "is_bonus": bool(row.is_bonus),
                "payment_line": row.payment_line,
                "first_line": row.first_line,
            }
        )

    for entry in manual_rows:
        at = entry.paid_at
        if at.year == month_start.year and entry.is_bonus:
            bonus_year_total += entry.amount
        if month_start <= at.date() < month_end:
            if not entry.is_bonus:
                executed += entry.amount
            items.append(
                {
                    "kind": "manual",
                    "id": entry.id,
                    "paid_at": at.isoformat(),
                    "amount": entry.amount,
                    "is_bonus": bool(entry.is_bonus),
                    "note": entry.note,
                    "file_hash": entry.file_hash,
                }
            )

    # ボーナス印が付いているが日時・金額が取れない分
    for row in rows:
        if row.file_hash in overridden:
            continue
        if row.is_bonus and (row.transaction_at is None or row.total_amount is None):
            bonus_unknown_date += 1

    items.sort(key=lambda x: x["paid_at"], reverse=True)

    target = await session.get(BudgetTarget, month_start)
    response.headers["Cache-Control"] = "private, no-cache"
    return {
        "month": month_start.strftime("%Y-%m"),
        "executed_amount": executed,
        "target_amount": target.target_amount if target else None,
        "target_note": target.note if target else None,
        "bonus_year_total": bonus_year_total,
        "bonus_unknown_count": bonus_unknown_date,
        "unextracted_count": unextracted,
        "unextracted_items": unextracted_items,
        "items": items,
    }


@router.post("/target")
async def save_target(
    body: TargetIn,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    month_start = _parse_month(body.month)
    target = await session.get(BudgetTarget, month_start)
    if target is None:
        target = BudgetTarget(month=month_start)
        session.add(target)
    target.target_amount = body.target_amount
    target.note = body.note
    await session.commit()
    return {"month": body.month, "target_amount": body.target_amount}


@router.post("/bonus/{file_hash}")
async def toggle_bonus(
    file_hash: str,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """ボーナス払いの印を付け外しする。"""
    _check_hash(file_hash)
    mark = await session.get(BonusMark, file_hash)
    if mark is None:
        session.add(BonusMark(file_hash=file_hash))
        is_bonus = True
    else:
        await session.delete(mark)
        is_bonus = False
    await session.commit()
    return {"file_hash": file_hash, "is_bonus": is_bonus}


@router.post("/manual")
async def create_manual(
    body: ManualIn,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    if body.file_hash:
        _check_hash(body.file_hash)
    entry = ManualEntry(
        paid_at=body.paid_at,
        amount=body.amount,
        note=body.note,
        is_bonus=body.is_bonus,
        file_hash=body.file_hash,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    return {"id": entry.id}


@router.put("/manual/{entry_id}")
async def update_manual(
    entry_id: int,
    body: ManualIn,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    entry = await session.get(ManualEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="not found")
    if body.file_hash:
        _check_hash(body.file_hash)
    entry.paid_at = body.paid_at
    entry.amount = body.amount
    entry.note = body.note
    entry.is_bonus = body.is_bonus
    entry.file_hash = body.file_hash
    await session.commit()
    return {"id": entry.id}


@router.delete("/manual/{entry_id}")
async def delete_manual(
    entry_id: int,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    result = await session.execute(
        delete(ManualEntry).where(ManualEntry.id == entry_id)
    )
    await session.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="not found")
    return {"id": entry_id, "deleted": True}


@router.get("/detail/{file_hash}")
async def get_detail(
    file_hash: str,
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """1枚分の OCR 行とラベルを返す。"""
    _check_hash(file_hash)
    result = await session.execute(text(LINES_SQL), {"file_hash": file_hash})
    lines = [
        {"line_index": row.line_index, "line_text": row.line_text, "spans": row.spans}
        for row in result
    ]
    response.headers["Cache-Control"] = "private, no-cache"
    return {"file_hash": file_hash, "lines": lines}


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


@router.get("/image/{file_hash}")
async def get_image(
    file_hash: str,
    request: Request,
    preview: bool = False,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """L1 の原本画像をハッシュで返す。preview=1 で縮小版を返す。

    URL がハッシュそのもので中身が変わらないため、ブラウザに
    長くキャッシュさせる。
    """
    _check_hash(file_hash)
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
