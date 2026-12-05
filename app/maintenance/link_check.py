# app/maintenance/link_check.py
"""
L1保存リンク確認 (読み取り専用)。

DB (l1_files) と CAS 実ファイルの対応を、次の3点で確認する。

1. DBの参照先ファイルが実在するか
2. 実ファイルをハッシュし直して記録 (file_hash) と一致するか (任意)
3. DBに記録のない孤児ファイルが残っていないか

自動修復はしない。結果は要約 dict として返し、実行記録への保存は
呼び出し側 (tasks.py のラッパ) が行う。

保存先へのアクセスは storage adapter 経由に限る。
なおハッシュ再計算は adapter の load() で内容を丸ごと読むため、
巨大なファイルではメモリに載る。現行のデータ (画像・CSV・GPX) では
問題になりにくいが、将来は adapter にチャンク読みを足す余地がある。
"""

import logging
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.storage import (
    LocalStorageAdapter,
    StorageAdapter,
    calculate_file_hash,
)
from app.layers.l1_raw.models import L1File

logger = logging.getLogger("datacore.maintenance.link_check")

# 要約に載せる異常リストの上限 (全件はログに出す)
MAX_REPORT_ITEMS = 100


def _capped(items: list[str]) -> list[str]:
    return items[:MAX_REPORT_ITEMS]


async def run_link_check(
    session: AsyncSession,
    *,
    verify_hashes: bool = False,
    storage: Optional[StorageAdapter] = None,
) -> dict[str, Any]:
    """
    リンク確認を実行し、結果の要約を返す。

    Args:
        session: DBセッション (読み取りのみ)
        verify_hashes: True のとき実ファイルのハッシュ再計算も行う
        storage: ストレージアダプタ (省略時はローカル実装)

    Returns:
        要約 dict:
            checked_count        確認対象のファイル数 (l1_files の行数)
            missing              実在しないファイルの file_hash (上限あり)
            missing_count        その総数
            hash_checked_count   ハッシュ再計算を行った件数
            hash_mismatch        再計算が記録と一致しなかった file_hash (上限あり)
            hash_mismatch_count  その総数
            orphans              DBに記録のない実ファイルの file_hash (上限あり)
            orphan_count         その総数
            verify_hashes        ハッシュ再計算を行ったか
    """
    if storage is None:
        storage = LocalStorageAdapter()

    rows = (
        await session.execute(select(L1File.file_hash))
    ).scalars().all()
    db_hashes = list(rows)
    db_hash_set = set(db_hashes)

    # 1. 存在確認 (+ 任意で 2. ハッシュ再計算)
    missing: list[str] = []
    hash_mismatch: list[str] = []
    hash_checked_count = 0

    for file_hash in db_hashes:
        if not await storage.exists(file_hash):
            missing.append(file_hash)
            continue

        if verify_hashes:
            content = await storage.load(file_hash)
            if content is None:
                # exists では見えたが読めなかったものは欠落として扱う
                missing.append(file_hash)
                continue

            hash_checked_count += 1
            if calculate_file_hash(content) != file_hash:
                hash_mismatch.append(file_hash)

    # 3. 孤児ファイルの検出 (実ファイルにあって DB にないもの)
    stored_hashes = await storage.list_file_hashes()
    orphans = sorted(stored_hashes - db_hash_set)

    if missing:
        logger.warning(
            "[LinkCheck] missing files: %d %s",
            len(missing),
            missing,
        )
    if hash_mismatch:
        logger.warning(
            "[LinkCheck] hash mismatches: %d %s",
            len(hash_mismatch),
            hash_mismatch,
        )
    if orphans:
        logger.warning(
            "[LinkCheck] orphan files: %d %s",
            len(orphans),
            orphans,
        )

    summary: dict[str, Any] = {
        "checked_count": len(db_hashes),
        "missing": _capped(missing),
        "missing_count": len(missing),
        "hash_checked_count": hash_checked_count,
        "hash_mismatch": _capped(hash_mismatch),
        "hash_mismatch_count": len(hash_mismatch),
        "orphans": _capped(orphans),
        "orphan_count": len(orphans),
        "verify_hashes": verify_hashes,
    }

    logger.info("[LinkCheck] summary: %s", summary)
    return summary
