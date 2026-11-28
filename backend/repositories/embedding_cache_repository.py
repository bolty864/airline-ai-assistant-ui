from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import EmbeddingCache


class EmbeddingCacheRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_many(self, model: str, hashes: list[str]) -> dict[str, list[float]]:
        if not hashes:
            return {}
        result = await self.session.execute(
            select(EmbeddingCache.content_hash, EmbeddingCache.embedding).where(
                EmbeddingCache.model == model, EmbeddingCache.content_hash.in_(hashes)
            )
        )
        return {h: np.asarray(e, dtype=np.float32).tolist() for h, e in result.all()}

    async def put_many(self, model: str, items: Iterable[tuple[str, list[float]]]) -> None:
        rows = [{"content_hash": h, "model": model, "embedding": v} for h, v in items]
        if rows:
            await self.session.execute(insert(EmbeddingCache).values(rows).on_conflict_do_nothing())
