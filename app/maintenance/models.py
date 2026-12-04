# app/maintenance/models.py
"""
maintenance ジョブの実行記録モデル。

リンク確認・バックアップ・アーカイブなど、周期ジョブの実行履歴を
1つのテーブルに共用で残す。「最後にいつ通ったか」をジョブ横断で
同じ形で見るためのもの。
"""

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, TimestampMixin


class MaintenanceJobRun(Base, TimestampMixin):
    """周期ジョブの実行記録 (1実行 = 1行)"""

    __tablename__ = "maintenance_job_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    job_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        comment="ジョブ名 (link_check, link_check_hash, backup, archive 等)",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="running",
        index=True,
        comment="ステータス (running, success, failed)",
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="開始日時",
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="終了日時",
    )
    summary: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=True,
        comment="結果の要約 (確認件数や異常の内訳)",
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
