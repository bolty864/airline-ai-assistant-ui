class GovernanceError(Exception):
    status_code = 400
    code = "governance_error"


class GovernanceNotFoundError(GovernanceError):
    status_code, code = 404, "governance_not_found"


class GovernanceValidationError(GovernanceError):
    status_code, code = 422, "governance_validation_failed"


class GovernanceConflictError(GovernanceError):
    status_code, code = 409, "governance_conflict"


class GovernanceServiceUnavailableError(GovernanceError):
    status_code, code = 503, "governance_service_unavailable"


class NotApprovedError(GovernanceError):
    status_code, code = 409, "not_approved_by_agent6"
