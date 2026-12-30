# app/api/upload_history.py
"""
アップロード履歴の読み取り専用集計。

アップロード画面に表示する「最終アップロード日時」を、
L1のアップロード履歴 (l1_file_uploads) から組み立てる。

- 全体: ログインユーザーのアップロード履歴のうち最新の created_at
- アドオンごと: そのアドオンに登録されているファイル (file_hash の集合) の中で
  アップロード日時が最新のものと、その日 (ローカル日付) に
  アップロードされたファイル名の一覧

アドオンの列挙について:
    有効なアドオンは settings.ENABLED_L3_ADDONS が正で、
    initializer もこの設定をもとに models を動的ロードしている。
    ただし「アドオン → file_hash を持つ代表モデル」の対応表は
    リポジトリ内に存在しないため、ここに最小の対応表を持つ。
    新しいアドオンを対象に加える場合は ADDON_FILE_MODELS に1行追加する。
    有効化されていても対応表に無いアドオンは警告ログを出してスキップする。
"""

import importlib
import logging
import uuid
from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.layers.l1_raw.models import L1FileUpload

logger = logging.getLogger("datacore.upload_history")

# アドオン名 -> (表示名, 代表モデルのクラス名)
# 代表モデルは「そのアドオンに登録されたファイル」を表すテーブルで、
# file_hash カラムを持つものを1つ選ぶ。
ADDON_FILE_MODELS: dict[str, tuple[str, str]] = {
    "finunce_parser": ("金融明細", "AccountStatement"),
    "gpx_stay": ("GPX滞在", "GpxStay"),
    "gpx_points": ("GPX点", "GpxPoint"),
    "receipt": ("レシート", "ReceiptTotal"),
    "receipt_classify_exp": ("レシート分類実験", "ReceiptClassifyExpRun"),
    "yomitoku_layout": ("Yomitokuレイアウト", "YomitokuLayoutRun"),
}


def _enabled_addons() -> list[str]:
    """settings.ENABLED_L3_ADDONS (カンマ区切り) をアドオン名のリストにする"""
    return [
        name.strip()
        for name in settings.ENABLED_L3_ADDONS.split(",")
        if name.strip()
    ]


def _load_addon_model(addon_name: str):
    """initializer と同じ方式でアドオンの models を動的ロードし、代表モデルを返す"""
    _, class_name = ADDON_FILE_MODELS[addon_name]
    module = importlib.import_module(
        f"app.layers.l3_structured.addons.{addon_name}.models"
    )
    return getattr(module, class_name)


async def _get_overall_last_uploaded_at(
    session: AsyncSession,
    user_uuid: uuid.UUID,
) -> datetime | None:
    """ユーザーのアップロード履歴全体の最新日時"""
    stmt = select(func.max(L1FileUpload.created_at)).where(
        L1FileUpload.user_id == user_uuid
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def _get_addon_last_upload(
    session: AsyncSession,
    user_uuid: uuid.UUID,
    addon_name: str,
    display_name: str,
    model,
) -> dict[str, Any]:
    """アドオンに登録されているファイルの最新アップロードと、その日のファイル一覧"""
    empty: dict[str, Any] = {
        "addon_name": addon_name,
        "display_name": display_name,
        "last_uploaded_at": None,
        "last_upload_date": None,
        "latest_file_name": None,
        "files_on_last_day": [],
    }

    # そのアドオンに登録されているファイルのハッシュ集合
    addon_hashes = select(model.file_hash).distinct()

    # アドオンのファイルに対するアップロード履歴の最新日時
    latest_stmt = (
        select(func.max(L1FileUpload.created_at))
        .where(L1FileUpload.user_id == user_uuid)
        .where(L1FileUpload.file_hash.in_(addon_hashes))
    )
    latest_at = (await session.execute(latest_stmt)).scalar_one_or_none()
    if latest_at is None:
        return empty

    # 「その日」は設定タイムゾーン (settings.TIMEZONE) のローカル日付で判定する
    tz = settings.tz_info
    latest_date = latest_at.astimezone(tz).date()
    day_start = datetime.combine(latest_date, time.min, tzinfo=tz)
    day_end = day_start + timedelta(days=1)

    files_stmt = (
        select(L1FileUpload)
        .where(L1FileUpload.user_id == user_uuid)
        .where(L1FileUpload.file_hash.in_(addon_hashes))
        .where(L1FileUpload.created_at >= day_start)
        .where(L1FileUpload.created_at < day_end)
        .order_by(L1FileUpload.created_at.desc())
    )
    rows = (await session.execute(files_stmt)).scalars().all()

    # 同一ファイルが同日に複数回上げられていても、ファイル名は1件だけ残す
    seen_hashes: set[str] = set()
    files_on_last_day: list[str] = []
    for row in rows:
        if row.file_hash in seen_hashes:
            continue
        seen_hashes.add(row.file_hash)
        files_on_last_day.append(row.original_filename)

    return {
        "addon_name": addon_name,
        "display_name": display_name,
        "last_uploaded_at": latest_at,
        "last_upload_date": latest_date,
        # 日付内の最新行 = アドオン全体の最新アップロード
        "latest_file_name": files_on_last_day[0] if files_on_last_day else None,
        "files_on_last_day": files_on_last_day,
    }


async def get_last_upload_summary(
    session: AsyncSession,
    user_id: str,
) -> dict[str, Any]:
    """
    最終アップロード日時のサマリを返す。

    - overall_last_uploaded_at: 全体の最終アップロード日時
    - addons: 有効なアドオンごとの最終アップロード日と、その日のファイル名一覧
    """
    user_uuid = uuid.UUID(user_id)

    overall = await _get_overall_last_uploaded_at(session, user_uuid)

    addons: list[dict[str, Any]] = []
    for addon_name in _enabled_addons():
        if addon_name not in ADDON_FILE_MODELS:
            logger.warning(
                f"[UploadHistory] アドオン '{addon_name}' は対応表に無いためスキップします"
            )
            continue

        display_name = ADDON_FILE_MODELS[addon_name][0]
        try:
            model = _load_addon_model(addon_name)
            addons.append(
                await _get_addon_last_upload(
                    session, user_uuid, addon_name, display_name, model
                )
            )
        except Exception:
            # 表示専用の集計なので、1アドオンの失敗で全体を落とさない
            logger.exception(
                f"[UploadHistory] アドオン '{addon_name}' の集計に失敗しました"
            )

    return {
        "overall_last_uploaded_at": overall,
        "addons": addons,
    }
