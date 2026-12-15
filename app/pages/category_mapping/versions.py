"""項目の対応表の版保存（L1）と復元。"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.infrastructure.storage import LocalStorageAdapter
from app.layers.l1_raw.service import L1FileIngestionService
from app.pages.category_mapping.common import (
    CATEGORY_TAGS_TABLE,
    SEED_TAGS_SQL,
    STORE_CATEGORIES_TABLE,
    STORE_RULES_TABLE,
    UPSERT_RULE_SQL,
    UPSERT_SQL,
    _ensure_tables,
    _initial_state,
)

logger = logging.getLogger("datacore.pages.category_mapping")

router = APIRouter(
    prefix="/api/v1/addon-app/category-mapping",
    tags=["addon_app_category_mapping"],
)

# ---------------------------------------------------------------------------
# 版の保存（L1）と復元
#
# 変更はテーブルへ即時書き込む。「保存」は対応表2テーブルの内容を
# JSON化してL1へ版として入れること。未保存とは、テーブルの内容が
# 最後の版（版が無ければ初期状態）と違う状態を指す。フラグは持たない。
# 初期状態は束の中の initial_state.json（収入・資金移動・その他、対応は空）。
# ---------------------------------------------------------------------------

VERSION_FILENAME_PREFIX = "category_mapping_"
JST = timezone(timedelta(hours=9))


class RestoreRequest(BaseModel):
    version_id: str


async def _current_state(session: AsyncSession) -> dict:
    tags = await session.execute(
        text(
            f"SELECT name, sort_order FROM {CATEGORY_TAGS_TABLE} "
            "ORDER BY sort_order, name"
        )
    )
    stores = await session.execute(
        text(
            f"SELECT store_name, category FROM {STORE_CATEGORIES_TABLE} "
            "ORDER BY store_name"
        )
    )
    rules = await session.execute(
        text(
            f"SELECT pattern, category FROM {STORE_RULES_TABLE} "
            "ORDER BY pattern"
        )
    )
    return {
        "kind": "category_mapping",
        "tags": [
            {"name": row.name, "sort_order": row.sort_order} for row in tags
        ],
        "stores": [
            {"store_name": row.store_name, "category": row.category}
            for row in stores
        ],
        "rules": [
            {"pattern": row.pattern, "category": row.category}
            for row in rules
        ],
    }


async def _list_versions(session: AsyncSession, user_id: str) -> list[dict]:
    """L1に入っている版を古い順に返す。"""
    result = await session.execute(
        text(
            """
            SELECT file_hash, original_filename, created_at
            FROM l1_file_uploads
            WHERE user_id = :user_id
              AND original_filename LIKE :prefix
            ORDER BY created_at, original_filename
            """
        ),
        {
            "user_id": uuid.UUID(user_id),
            "prefix": VERSION_FILENAME_PREFIX + "%",
        },
    )
    storage = LocalStorageAdapter()
    versions = []
    for row in result:
        content = await storage.load(row.file_hash)
        if not content:
            continue
        try:
            state = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if state.get("kind") != "category_mapping":
            continue
        # 古い版に無いキーは空で補い、未保存判定を狂わせない。
        state.setdefault("tags", [])
        state.setdefault("stores", [])
        state.setdefault("rules", [])
        versions.append(
            {
                "version_id": row.file_hash,
                "filename": row.original_filename,
                "created_at": row.created_at.isoformat(),
                "state": state,
            }
        )
    return versions


async def _apply_state(session: AsyncSession, state: dict) -> None:
    """テーブルの内容を指定した状態で置き換える。"""
    await session.execute(text(f"DELETE FROM {STORE_CATEGORIES_TABLE}"))
    await session.execute(text(f"DELETE FROM {CATEGORY_TAGS_TABLE}"))
    await session.execute(text(f"DELETE FROM {STORE_RULES_TABLE}"))
    for tag in state.get("tags", []):
        await session.execute(
            text(SEED_TAGS_SQL),
            {"name": tag["name"], "sort_order": tag["sort_order"]},
        )
    for store in state.get("stores", []):
        await session.execute(
            text(UPSERT_SQL),
            {"store_name": store["store_name"], "category": store["category"]},
        )
    for rule in state.get("rules", []):
        await session.execute(
            text(UPSERT_RULE_SQL),
            {"pattern": rule["pattern"], "category": rule["category"]},
        )
    await session.commit()


async def _version_status(session: AsyncSession, user_id: str) -> dict:
    current = await _current_state(session)
    versions = await _list_versions(session, user_id)
    latest_state = versions[-1]["state"] if versions else _initial_state()
    return {
        "unsaved": current != latest_state,
        "versions": [
            {
                "version_id": v["version_id"],
                "filename": v["filename"],
                "created_at": v["created_at"],
            }
            for v in reversed(versions)
        ],
    }


@router.get("/versions")
async def list_versions(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """未保存かどうかと、版の一覧（新しい順）を返す。"""
    await _ensure_tables(session)
    status = await _version_status(session, user_id)
    response.headers["Cache-Control"] = "private, no-cache"
    return status


@router.post("/save")
async def save_version(
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """現在の対応表をJSON化してL1へ版として入れる。"""
    await _ensure_tables(session)
    state = await _current_state(session)
    content = json.dumps(
        state, ensure_ascii=False, sort_keys=True, indent=2
    ).encode("utf-8")
    filename = (
        VERSION_FILENAME_PREFIX
        + datetime.now(JST).strftime("%Y%m%d_%H%M%S")
        + ".json"
    )
    service = L1FileIngestionService(LocalStorageAdapter())
    results = await service.ingest_files(
        session, uuid.UUID(user_id), [(filename, content)]
    )
    await session.commit()
    if not results or not results[0][1]:
        raise HTTPException(status_code=500, detail="L1への保存に失敗しました")
    logger.info("対応表の版を保存しました: %s", filename)
    return await _version_status(session, user_id)


@router.post("/restore")
async def restore_version(
    body: RestoreRequest,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """指定した版（または初期状態）へテーブルを戻す。

    戻した直後は未保存の状態になり、保存すると新しい版になる。
    """
    await _ensure_tables(session)
    if body.version_id == "initial":
        state = _initial_state()
    else:
        versions = await _list_versions(session, user_id)
        match = [v for v in versions if v["version_id"] == body.version_id]
        if not match:
            raise HTTPException(status_code=404, detail="版が見つかりません")
        state = match[0]["state"]
    await _apply_state(session, state)
    return await _version_status(session, user_id)


@router.post("/discard")
async def discard_changes(
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """未保存の変更を破棄し、最後の版（無ければ初期状態）へ戻す。"""
    await _ensure_tables(session)
    versions = await _list_versions(session, user_id)
    state = versions[-1]["state"] if versions else _initial_state()
    await _apply_state(session, state)
    return await _version_status(session, user_id)


