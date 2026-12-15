"""項目の対応表アドオンの共通部分。

テーブル名、初期状態、テーブル作成など、api.py と versions.py の
両方が使うものを置く。
"""

import asyncio
import json
import logging
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.pages.category_mapping import models

logger = logging.getLogger("datacore.pages.category_mapping")

STORE_CATEGORIES_TABLE = models.StoreCategory.__tablename__
CATEGORY_TAGS_TABLE = models.CategoryTag.__tablename__
STORE_RULES_TABLE = models.StoreRule.__tablename__

DEFAULT_CATEGORY = "その他"

# 初期状態は束の中の initial_state.json（収入・資金移動・その他、対応は空）。
INITIAL_STATE_PATH = Path(__file__).resolve().parent / "initial_state.json"


def _initial_state() -> dict:
    return json.loads(INITIAL_STATE_PATH.read_text(encoding="utf-8"))


SEED_TAGS_SQL = f"""
INSERT INTO {CATEGORY_TAGS_TABLE} (name, sort_order)
VALUES (:name, :sort_order)
ON CONFLICT (name) DO NOTHING
"""

LIST_TAGS_SQL = f"""
SELECT name FROM {CATEGORY_TAGS_TABLE}
ORDER BY sort_order, created_at, name
"""

UPSERT_SQL = f"""
INSERT INTO {STORE_CATEGORIES_TABLE} (store_name, category, updated_at)
VALUES (:store_name, :category, now())
ON CONFLICT (store_name) DO UPDATE
SET category = EXCLUDED.category, updated_at = now()
"""

UPSERT_RULE_SQL = f"""
INSERT INTO {STORE_RULES_TABLE} (pattern, category, updated_at)
VALUES (:pattern, :category, now())
ON CONFLICT (pattern) DO UPDATE
SET category = EXCLUDED.category, updated_at = now()
"""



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


_ensure_lock = asyncio.Lock()
_ensured = False


async def _ensure_tables(session: AsyncSession) -> None:
    """テーブル作成はプロセス内で1回だけ行う。

    画面は複数のAPIを並行に呼ぶため、毎回 ALTER TABLE を出すと
    ロックを取り合ってデッドロックになる（2026-12-16 実環境）。
    """
    global _ensured
    if _ensured:
        return
    async with _ensure_lock:
        if _ensured:
            return
        await _ensure_tables_once(session)
        _ensured = True


async def _ensure_tables_once(session: AsyncSession) -> None:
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


