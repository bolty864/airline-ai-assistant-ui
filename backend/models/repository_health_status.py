from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class RepositoryHealthStatus(Base):
    __tablename__ = "repository_health_status"
    __table_args__ = (UniqueConstraint("resource_key", name="uq_repository_health_resource"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    resource_key: Mapped[str] = mapped_column(String(300), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(150))
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="SET NULL")
    )
    issue_type: Mapped[str] = mapped_column(String(50), nullable=False, default="NONE")
    recovery_status: Mapped[str] = mapped_column(String(50), nullable=False, default="HEALTHY")
    expected_hash: Mapped[str | None] = mapped_column(String(64))
    actual_hash: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    detected_at: Mapped[datetime | None] = mapped_column(DateTime)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime)
