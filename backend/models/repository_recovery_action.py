from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class RepositoryRecoveryAction(Base):
    __tablename__ = "repository_recovery_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    resource_key: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(150))
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="SET NULL"), index=True
    )
    issue_type: Mapped[str] = mapped_column(String(50), nullable=False)
    recovery_status: Mapped[str] = mapped_column(String(50), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
