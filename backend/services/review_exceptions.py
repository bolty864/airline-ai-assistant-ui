"""Agent 6 exceptions. Each carries its HTTP status and a stable machine-readable code."""
from __future__ import annotations


class ReviewError(Exception):
    status_code = 400
    code = "review_error"


class ReviewNotFoundError(ReviewError):
    status_code, code = 404, "review_not_found"


class EntityNotFoundError(ReviewError):
    status_code, code = 404, "entity_not_found"


class AuthenticationRequiredError(ReviewError):
    status_code, code = 401, "authentication_required"


class PermissionDeniedError(ReviewError):
    status_code, code = 403, "permission_denied"


class SegregationOfDutiesError(ReviewError):
    status_code, code = 403, "segregation_of_duties"


class ReviewValidationError(ReviewError):
    status_code, code = 422, "review_validation_failed"


class InvalidTransitionError(ReviewError):
    status_code, code = 409, "invalid_status_transition"


class DuplicateReviewError(ReviewError):
    status_code, code = 409, "review_already_open"


class EntityNotReviewableError(ReviewError):
    status_code, code = 409, "entity_not_reviewable"


class StaleReviewError(ReviewError):
    """The artifact changed after it was submitted, so the officer would approve text they never saw."""
    status_code, code = 409, "stale_review"


class DependencyNotApprovedError(ReviewError):
    status_code, code = 409, "dependency_not_approved"


class EscalationLimitError(ReviewError):
    status_code, code = 409, "escalation_limit_reached"
