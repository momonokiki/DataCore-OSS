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

import importlib.util
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session

logger = logging.getLogger("datacore.pages.category_mapping")

# テーブル定義は同じ束の models.py が正。api.py は loader から
# 単体ファイルとして読み込まれるため、相対 import ではなくパスで読む。
_models_spec = importlib.util.spec_from_file_location(
    "datacore_page_category_mapping_models",
    Path(__file__).resolve().parent / "models.py",
)
models = importlib.util.module_from_spec(_models_spec)
_models_spec.loader.exec_module(models)

STORE_CATEGORIES_TABLE = models.StoreCategory.__tablename__
CATEGORY_TAGS_TABLE = models.CategoryTag.__tablename__

router = APIRouter(prefix="/api/v1/addon-app/category-mapping", tags=["addon_app_category_mapping"])

# 初期の項目。並び順つきでタグテーブルへ投入する。
# 「その他」は未分類の受け皿なので、追加した項目より後ろに置く。
INITIAL_CATEGORIES = [
    ("食品", 10),
    ("日用品", 20),
    ("外食", 30),
    ("コンビニ", 40),
    ("クリエイトSD", 50),
    # 収入と資金移動は支出ではないため、月別集計の合計には含めない。
    ("収入", 800),
    ("資金移動", 810),
    ("その他", 900),
]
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

STORES_SQL = f"""
SELECT
    {STORE_NAME_EXPR} AS store_name,
    COUNT(*) AS tx_count,
    SUM(t.amount) AS total_amount,
    MIN(t.transaction_date) AS first_date,
    MAX(t.transaction_date) AS last_date,
    COALESCE(m.category, :default_category) AS category
FROM addon_l3_kakeibo_transactions t
JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
LEFT JOIN {STORE_CATEGORIES_TABLE} m
    ON m.store_name = {STORE_NAME_EXPR}
WHERE s.account_id IN ('jcb_card', 'yucho_bank')
GROUP BY {STORE_NAME_EXPR}, m.category
ORDER BY tx_count DESC, total_amount DESC
"""

MONTHLY_SQL = f"""
SELECT
    DATE_TRUNC('month', t.transaction_date)::date AS month,
    COALESCE(m.category, :default_category) AS category,
    SUM(t.amount) AS total_amount,
    COUNT(*) AS tx_count
FROM addon_l3_kakeibo_transactions t
JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
LEFT JOIN {STORE_CATEGORIES_TABLE} m
    ON m.store_name = {STORE_NAME_EXPR}
WHERE s.account_id IN ('jcb_card', 'yucho_bank')
GROUP BY DATE_TRUNC('month', t.transaction_date)::date, m.category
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
            ],
        )
    )
    # 旧形のテーブル（時刻列が片方だけ）へ、不足する時刻列を足す。
    for table in (STORE_CATEGORIES_TABLE, CATEGORY_TAGS_TABLE):
        for column in ("created_at", "updated_at"):
            await session.execute(
                text(
                    f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "
                    f"{column} TIMESTAMPTZ NOT NULL DEFAULT now()"
                )
            )
    for name, sort_order in INITIAL_CATEGORIES:
        await session.execute(
            text(SEED_TAGS_SQL), {"name": name, "sort_order": sort_order}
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
