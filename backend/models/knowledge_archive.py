from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class KnowledgeArchive(Base):
    __tablename__ = "knowledge_archive"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    archived_version_id: Mapped[int] = mapped_column(ForeignKey("knowledge_versions.id", ondelete="CASCADE"),
                                                       nullable=False)
    archive_reason: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
