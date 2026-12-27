"""今月の決済アドオンが持つテーブル定義。

ニアリアルタイム集計はレシートだけを材料にし、明細突合は含まない。
テーブル名は addon_app_<アドオン名>_<機能名> の形。
"""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, TimestampMixin


class BudgetTarget(Base, TimestampMixin):
    """月ごとの予算目標額（決めたことの記録）。"""

    __tablename__ = "addon_app_monthly_payments_budget_targets"

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    target_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)


class BonusMark(Base, TimestampMixin):
    """ボーナス払いに逃がしたレシートの印（判定の記録）。"""

    __tablename__ = "addon_app_monthly_payments_bonus_marks"

    file_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)


class ManualEntry(Base, TimestampMixin):
    """レシートの無い手入力決済。"""

    __tablename__ = "addon_app_monthly_payments_manual_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_bonus: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    # レシートに紐付く手入力は、抽出不足の補いと訂正を兼ねる。
    # ハッシュの付いた手入力があるレシートは、集計APIが抽出結果を
    # 外して手入力を優先する。
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class BonusEvent(Base, TimestampMixin):
    """ボーナス払いに逃がす／戻す出来事の記録（追記のみ）。

    現在の状態は対象ごとの最後の出来事で決まる。いつ逃がしたかで、
    この機能がニアリアルタイムのものか月締めのものかが見えるため、
    履歴として残す。対象はレシート（file_hash）か手入力
    （manual_entry_id）のどちらか。会計IDができたら移す。
    """

    __tablename__ = "addon_app_monthly_payments_bonus_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    manual_entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)  # mark / unmark
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
