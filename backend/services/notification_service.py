"""Best-effort notifications. Never raises: a failed notification must not undo a committed decision.

Always writes a structured log line; additionally POSTs JSON to a webhook when REVIEW_NOTIFICATION_WEBHOOK_URL is
set. The payload carries a top-level "text", so Slack and Microsoft Teams incoming webhooks accept it as is.
"""
from __future__ import annotations

import logging
from enum import StrEnum
from typing import Any

import httpx

from models.review_request import ReviewRequest
from settings import Settings

log = logging.getLogger("aerocomply.review.notify")


class NotificationEvent(StrEnum):
    REVIEW_CREATED = "REVIEW_CREATED"
    REVIEW_ASSIGNED = "REVIEW_ASSIGNED"
    REVIEW_APPROVED = "REVIEW_APPROVED"
    REVIEW_REJECTED = "REVIEW_REJECTED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    REVIEW_RESUBMITTED = "REVIEW_RESUBMITTED"
    REVIEW_PUBLISHED = "REVIEW_PUBLISHED"
    REVIEW_ESCALATED = "REVIEW_ESCALATED"


class NotificationService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _recipients(self, event: NotificationEvent, review: ReviewRequest) -> list[str]:
        if event in (NotificationEvent.REVIEW_CREATED, NotificationEvent.REVIEW_ASSIGNED,
                     NotificationEvent.REVIEW_RESUBMITTED, NotificationEvent.REVIEW_ESCALATED):
            people = [review.escalated_to or review.assigned_reviewer]
        else:                                           # outcomes go back to whoever submitted the artifact
            people = [review.submitted_by]
        return [p for p in people if p]

    async def notify(self, event: NotificationEvent, review: ReviewRequest, **extra: Any) -> None:
        payload = {
            "event": event.value, "review_id": review.id, "entity_type": review.entity_type,
            "entity_id": review.entity_id, "title": review.title, "priority": review.priority,
            "review_status": review.review_status, "recipients": self._recipients(event, review),
            "text": f"[AeroComply] {event.value}: review #{review.id} - {review.title or review.entity_type} "
                    f"({review.priority}, {review.review_status})",
            **extra,
        }
        log.info("review notification", extra={k: v for k, v in payload.items() if k != "text"})
        url = self.settings.review_notification_webhook_url
        if not url:
            return
        try:
            async with httpx.AsyncClient(timeout=self.settings.review_notification_timeout_seconds) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
        except Exception:                                # noqa: BLE001 - notifications are best effort
            log.warning("review notification webhook failed", exc_info=True,
                        extra={"review_id": review.id, "event": event.value})
