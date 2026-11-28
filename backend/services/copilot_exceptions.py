class CopilotError(Exception):
    status_code = 400
    code = "copilot_error"


class CopilotValidationError(CopilotError):
    status_code, code = 422, "copilot_validation_failed"


class CopilotServiceError(CopilotError):
    status_code, code = 503, "copilot_service_unavailable"
