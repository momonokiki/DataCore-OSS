"""項目の対応表（店名→項目）の作業用 API。

JCB・ゆうちょ明細の利用先名（括弧以降の注記を除いたもの）を一覧し、
項目への分類を models.py の StoreCategory テーブルへ保存する。
分類は本人の判断の記録であり、明細そのものは書き換えない。
未分類の利用先は「その他」として扱う。

項目（タグ）自体は models.py の CategoryTag テーブルで持ち、
画面から追加・削除できる。初期状態は initial_state.json。

月×項目の集計は、保存された対応表を使ってその場で計算する。
結果は保存しない。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user_id
from app.infrastructure.db.session import get_db_session

logger = logging.getLogger("datacore.pages.category_mapping")

from app.pages.category_mapping import versions
from app.pages.category_mapping.common import (
    CATEGORY_TAGS_TABLE,
    DEFAULT_CATEGORY,
    STORE_CATEGORIES_TABLE,
    STORE_RULES_TABLE,
    UPSERT_RULE_SQL,
    UPSERT_SQL,
    _ensure_tables,
    _list_categories,
)


router = APIRouter(prefix="/api/v1/addon-app/category-mapping", tags=["addon_app_category_mapping"])
router.include_router(versions.router)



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

class CategoryUpdate(BaseModel):
    store_name: str
    category: str


class TagCreate(BaseModel):
    name: str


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
# 文字列ルール（* は任意の文字列）
# ---------------------------------------------------------------------------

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


class TagDelete(BaseModel):
    name: str


# 合計から除く特殊項目と未分類の受け皿は削除できない。
PROTECTED_CATEGORIES = {"収入", "資金移動", DEFAULT_CATEGORY}


@router.post("/categories/delete")
async def delete_category(
    body: TagDelete,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """項目を削除する。その項目への割り当て（手分類とルール）も消す。

    残ったルールに当たればその項目、当たらなければ表示は「その他」
    になる。「その他」へ書き換えて固定はしない。
    """
    name = body.name.strip()
    if name in PROTECTED_CATEGORIES:
        raise HTTPException(status_code=400, detail="この項目は削除できません")
    await _ensure_tables(session)
    categories = await _list_categories(session)
    if name not in categories:
        raise HTTPException(status_code=404, detail="項目が見つかりません")
    await session.execute(
        text(f"DELETE FROM {STORE_CATEGORIES_TABLE} WHERE category = :name"),
        {"name": name},
    )
    await session.execute(
        text(f"DELETE FROM {STORE_RULES_TABLE} WHERE category = :name"),
        {"name": name},
    )
    await session.execute(
        text(f"DELETE FROM {CATEGORY_TAGS_TABLE} WHERE name = :name"),
        {"name": name},
    )
    await session.commit()
    logger.info("項目を削除しました: %s", name)
    return {"categories": await _list_categories(session)}


class TagMove(BaseModel):
    name: str
    direction: str  # "up" または "down"


@router.post("/categories/move")
async def move_category(
    body: TagMove,
    user_id: str = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_db_session),
):
    """項目の並び順を1つ入れ替える。"""
    if body.direction not in ("up", "down"):
        raise HTTPException(status_code=400, detail="direction は up か down")
    await _ensure_tables(session)
    result = await session.execute(
        text(
            f"SELECT name, sort_order FROM {CATEGORY_TAGS_TABLE} "
            "ORDER BY sort_order, created_at, name"
        )
    )
    rows = [(row.name, row.sort_order) for row in result]
    names = [name for name, _ in rows]
    if body.name not in names:
        raise HTTPException(status_code=404, detail="項目が見つかりません")
    index = names.index(body.name)
    other = index - 1 if body.direction == "up" else index + 1
    if other < 0 or other >= len(rows):
        return {"categories": names}
    # sort_order が同じ値でも入れ替わるよう、並び全体へ振り直す。
    rows[index], rows[other] = rows[other], rows[index]
    for position, (name, _) in enumerate(rows):
        await session.execute(
            text(
                f"UPDATE {CATEGORY_TAGS_TABLE} SET sort_order = :sort_order "
                "WHERE name = :name"
            ),
            {"sort_order": (position + 1) * 10, "name": name},
        )
    await session.commit()
    logger.info("項目の並びを入れ替えました: %s %s", body.name, body.direction)
    return {"categories": [name for name, _ in rows]}
