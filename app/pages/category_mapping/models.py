"""項目の対応表アドオンが持つテーブル定義。

このアドオンは読み側だが、分類の判断を保存するため DB を持つ。
テーブル名は addon_app_<アドオン名>_<機能名> の形。
"""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, TimestampMixin


class StoreCategory(Base, TimestampMixin):
    """利用先名→項目の対応表（本人の分類判断の記録）。"""

    __tablename__ = "addon_app_category_mapping_store_categories"

    store_name: Mapped[str] = mapped_column(String(512), primary_key=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)


class CategoryTag(Base, TimestampMixin):
    """項目（タグ）の一覧と並び順。"""

    __tablename__ = "addon_app_category_mapping_category_tags"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="100"
    )
