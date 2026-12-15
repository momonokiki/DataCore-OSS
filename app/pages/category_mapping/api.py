"""項目の対応表（店名→項目）の作業用 API。

JCB・ゆうちょ明細の利用先名（括弧以降の注記を除いたもの）を一覧し、
項目への分類を models.py の StoreCategory テーブルへ保存する。
分類は本人の判断の記録であり、明細そのものは書き換えない。
未分類の利用先は「その他」として扱う。

項目（タグ）自体は models.py の CategoryTag テーブルで持ち、
画面から追加できる。初期の6項目は初回アクセス時に投入する。

月×項目の集計は、保存された対応表を使ってその場で計算する。
結果は保存しない。
"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session
from app.infrastructure.storage import LocalStorageAdapter
from app.layers.l1_raw.service import L1FileIngestionService

logger = logging.getLogger("datacore.pages.category_mapping")

# テーブル定義は同じ束の models.py が正。initializer のテーブル作成と
# 同じモジュール実体を共有するため、通常の import で読む。
from app.pages.category_mapping import models

STORE_CATEGORIES_TABLE = models.StoreCategory.__tablename__
CATEGORY_TAGS_TABLE = models.CategoryTag.__tablename__
STORE_RULES_TABLE = models.StoreRule.__tablename__

router = APIRouter(prefix="/api/v1/addon-app/category-mapping", tags=["addon_app_category_mapping"])

# 初期状態は束の中の initial_state.json（収入・資金移動・その他、対応は空）。
INITIAL_STATE_PATH = Path(__file__).resolve().parent / "initial_state.json"


DEFAULT_CATEGORY = "その他"


SEED_TAGS_SQL = f"""
INSERT INTO {CATEGORY_TAGS_TABLE} (name, sort_order)
VALUES (:name, :sort_order)
ON CONFLICT (name) DO NOTHING
"""

LIST_TAGS_SQL = f"""
SELECT name FROM {CATEGORY_TAGS_TABLE}
ORDER BY sort_order, created_at, name
"""

ADD_TAG_SQL = f"""
INSERT INTO {CATEGORY_TAGS_TABLE} (name, sort_order)
VALUES (
    :name,
    COALESCE(
        (SELECT MAX(sort_order) FROM {CATEGORY_TAGS_TABLE}
         WHERE sort_order < 900),
        0
    ) + 10
)
ON CONFLICT (name) DO NOTHING
RETURNING name
"""

# 利用先名は括弧以降（支払い方法などの注記）を除いて集計する。
STORE_NAME_EXPR = "TRIM(SPLIT_PART(SPLIT_PART(t.description, '(', 1), '（', 1))"

# パターン中の * を任意の文字列として扱う。% と _ は文字として逃がす。
RULE_MATCH_JOIN = f"""
LEFT JOIN LATERAL (
    SELECT category
    FROM {STORE_RULES_TABLE}
    WHERE {{store_expr}} LIKE
        REPLACE(
            REPLACE(
                REPLACE(REPLACE(pattern, '\\', '\\\\'), '%', '\\%'),
                '_', '\\_'
            ),
            '*', '%'
        ) ESCAPE '\\'
    ORDER BY LENGTH(REPLACE(pattern, '*', '')) DESC, pattern
    LIMIT 1
) r ON true
"""

STORES_SQL = f"""
SELECT
    {STORE_NAME_EXPR} AS store_name,
    COUNT(*) AS tx_count,
    SUM(t.amount) AS total_amount,
    MIN(t.transaction_date) AS first_date,
    MAX(t.transaction_date) AS last_date,
    COALESCE(m.category, r.category, :default_category) AS category,
    (m.category IS NULL AND r.category IS NOT NULL) AS by_rule
FROM addon_l3_kakeibo_transactions t
JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
LEFT JOIN {STORE_CATEGORIES_TABLE} m
    ON m.store_name = {STORE_NAME_EXPR}
{RULE_MATCH_JOIN.format(store_expr=STORE_NAME_EXPR)}
WHERE s.account_id IN ('jcb_card', 'yucho_bank')
GROUP BY {STORE_NAME_EXPR}, m.category, r.category
ORDER BY tx_count DESC, total_amount DESC
"""

MONTHLY_SQL = f"""
SELECT
    DATE_TRUNC('month', t.transaction_date)::date AS month,
    COALESCE(m.category, r.category, :default_category) AS category,
    SUM(t.amount) AS total_amount,
    COUNT(*) AS tx_count
FROM addon_l3_kakeibo_transactions t
JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
LEFT JOIN {STORE_CATEGORIES_TABLE} m
    ON m.store_name = {STORE_NAME_EXPR}
{RULE_MATCH_JOIN.format(store_expr=STORE_NAME_EXPR)}
WHERE s.account_id IN ('jcb_card', 'yucho_bank')
GROUP BY DATE_TRUNC('month', t.transaction_date)::date, COALESCE(m.category, r.category, :default_category)
ORDER BY month, category
"""

UPSERT_SQL = f"""
INSERT INTO {STORE_CATEGORIES_TABLE} (store_name, category, updated_at)
VALUES (:store_name, :category, now())
ON CONFLICT (store_name) DO UPDATE
SET category = EXCLUDED.category, updated_at = now()
"""


class CategoryUpdate(BaseModel):
    store_name: str
    category: str


class TagCreate(BaseModel):
    name: str


# テーブル名は addon_app_<アドオン名>_<機能名> の形。
# 旧名のテーブルがあれば中身ごと移す。
RENAME_OLD_TABLES_SQL = [
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT FROM pg_tables
                   WHERE tablename = 'addon_store_categories')
           AND NOT EXISTS (SELECT FROM pg_tables
                   WHERE tablename =
                       'addon_app_category_mapping_store_categories') THEN
            ALTER TABLE addon_store_categories
                RENAME TO addon_app_category_mapping_store_categories;
        END IF;
    END $$
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT FROM pg_tables
                   WHERE tablename = 'addon_store_category_tags')
           AND NOT EXISTS (SELECT FROM pg_tables
                   WHERE tablename =
                       'addon_app_category_mapping_category_tags') THEN
            ALTER TABLE addon_store_category_tags
                RENAME TO addon_app_category_mapping_category_tags;
        END IF;
    END $$
    """,
]


async def _ensure_tables(session: AsyncSession) -> None:
    for sql in RENAME_OLD_TABLES_SQL:
        await session.execute(text(sql))
    # 読み側アドオンには setup の仕組みがまだ無いため、初回アクセス時に作る。
    # リネームと同じコネクションで実行し、同一トランザクションに閉じる。
    # エンジン経由の別コネクションだと、未コミットのリネームと待ち合う。
    connection = await session.connection()
    await connection.run_sync(
        lambda sync_connection: models.Base.metadata.create_all(
            sync_connection,
            tables=[
                models.StoreCategory.__table__,
                models.CategoryTag.__table__,
                models.StoreRule.__table__,
            ],
        )
    )
    # 旧形のテーブル（時刻列が片方だけ）へ、不足する時刻列を足す。
    for table in (STORE_CATEGORIES_TABLE, CATEGORY_TAGS_TABLE, STORE_RULES_TABLE):
        for column in ("created_at", "updated_at"):
            await session.execute(
                text(
                    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "
                    f"{column} TIMESTAMPTZ NOT NULL DEFAULT now()"
                )
            )
    # 初期状態（initial_state.json、収入・資金移動・その他）の投入はタグが空の
    # ときだけ。版の復元で初期状態へ戻した後に、再投入で戻らない
    # ようにする。
    existing = await session.execute(
        text(f"SELECT COUNT(*) FROM {CATEGORY_TAGS_TABLE}")
    )
    if existing.scalar_one() == 0:
        for tag in _initial_state()["tags"]:
            await session.execute(
                text(SEED_TAGS_SQL),
                {"name": tag["name"], "sort_order": tag["sort_order"]},
            )
    await session.commit()


async def _list_categories(session: AsyncSession) -> list[str]:
    result = await session.execute(text(LIST_TAGS_SQL))
    return [row.name for row in result]


@router.get("/stores")
async def list_stores(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """利用先の一覧（件数・合計金額・現在の項目）を件数の多い順に返す。"""
    await _ensure_tables(session)
    categories = await _list_categories(session)
    result = await session.execute(
        text(STORES_SQL), {"default_category": DEFAULT_CATEGORY}
    )
    stores = [
        {
            "store_name": row.store_name,
            "tx_count": row.tx_count,
            "total_amount": float(row.total_amount),
            "first_date": row.first_date.isoformat(),
            "last_date": row.last_date.isoformat(),
            "category": row.category,
            "by_rule": row.by_rule,
        }
        for row in result
    ]
    response.headers["Cache-Control"] = "private, no-cache"
    return {"categories": categories, "stores": stores}


@router.post("/stores/category")
async def update_store_category(
    body: CategoryUpdate,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """利用先1件の項目を保存する。"""
    if not body.store_name.strip():
        raise HTTPException(status_code=400, detail="利用先名が空です")
    await _ensure_tables(session)
    categories = await _list_categories(session)
    if body.category not in categories:
        raise HTTPException(status_code=400, detail="未知の項目です")
    await session.execute(
        text(UPSERT_SQL),
        {"store_name": body.store_name, "category": body.category},
    )
    await session.commit()
    logger.info("項目を保存しました: %s -> %s", body.store_name, body.category)
    return {"store_name": body.store_name, "category": body.category}


@router.post("/categories")
async def add_category(
    body: TagCreate,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """項目（タグ）を追加する。既にある名前はそのまま返す。"""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="項目名が空です")
    if len(name) > 50:
        raise HTTPException(status_code=400, detail="項目名が長すぎます")
    await _ensure_tables(session)
    result = await session.execute(text(ADD_TAG_SQL), {"name": name})
    added = result.first() is not None
    await session.commit()
    if added:
        logger.info("項目を追加しました: %s", name)
    categories = await _list_categories(session)
    return {"added": added, "categories": categories}


@router.get("/monthly")
async def monthly_totals(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """対応表を使った月×項目の使用額を返す。"""
    await _ensure_tables(session)
    categories = await _list_categories(session)
    result = await session.execute(
        text(MONTHLY_SQL), {"default_category": DEFAULT_CATEGORY}
    )
    rows = [
        {
            "month": row.month.isoformat(),
            "category": row.category,
            "total_amount": float(row.total_amount),
            "tx_count": row.tx_count,
        }
        for row in result
    ]
    response.headers["Cache-Control"] = "private, no-cache"
    return {"categories": categories, "rows": rows}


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


def _initial_state() -> dict:
    return json.loads(INITIAL_STATE_PATH.read_text(encoding="utf-8"))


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


# ---------------------------------------------------------------------------
# 文字列ルール（* は任意の文字列）
# ---------------------------------------------------------------------------

UPSERT_RULE_SQL = f"""
INSERT INTO {STORE_RULES_TABLE} (pattern, category, updated_at)
VALUES (:pattern, :category, now())
ON CONFLICT (pattern) DO UPDATE
SET category = EXCLUDED.category, updated_at = now()
"""


class RuleCreate(BaseModel):
    pattern: str
    category: str


class RuleDelete(BaseModel):
    pattern: str


async def _list_rules(session: AsyncSession) -> list[dict]:
    result = await session.execute(
        text(
            f"SELECT pattern, category FROM {STORE_RULES_TABLE} "
            "ORDER BY pattern"
        )
    )
    return [
        {"pattern": row.pattern, "category": row.category} for row in result
    ]


@router.get("/rules")
async def list_rules(
    response: Response,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    await _ensure_tables(session)
    response.headers["Cache-Control"] = "private, no-cache"
    return {"rules": await _list_rules(session)}


@router.post("/rules")
async def upsert_rule(
    body: RuleCreate,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    pattern = body.pattern.strip()
    if not pattern:
        raise HTTPException(status_code=400, detail="パターンが空です")
    await _ensure_tables(session)
    categories = await _list_categories(session)
    if body.category not in categories:
        raise HTTPException(status_code=400, detail="未知の項目です")
    await session.execute(
        text(UPSERT_RULE_SQL),
        {"pattern": pattern, "category": body.category},
    )
    await session.commit()
    logger.info("ルールを保存しました: %s -> %s", pattern, body.category)
    return {"rules": await _list_rules(session)}


@router.post("/rules/delete")
async def delete_rule(
    body: RuleDelete,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    await _ensure_tables(session)
    await session.execute(
        text(f"DELETE FROM {STORE_RULES_TABLE} WHERE pattern = :pattern"),
        {"pattern": body.pattern},
    )
    await session.commit()
    return {"rules": await _list_rules(session)}
