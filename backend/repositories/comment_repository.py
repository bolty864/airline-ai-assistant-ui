from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.review_comment import ReviewComment


class CommentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, review_id: int, reviewer: str, text: str, comment_type: str) -> ReviewComment:
        comment = ReviewComment(review_request_id=review_id, reviewer=reviewer, comment_text=text,
                                comment_type=comment_type)
        self.session.add(comment)
        await self.session.flush()
        return comment

    async def list_for_review(self, review_id: int) -> list[ReviewComment]:
        stmt = (select(ReviewComment).where(ReviewComment.review_request_id == review_id)
                .order_by(ReviewComment.created_at, ReviewComment.id))
        return list((await self.session.execute(stmt)).scalars().all())
