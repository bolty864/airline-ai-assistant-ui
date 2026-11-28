class SelfHealingError(Exception):
    status_code = 400
    code = "self_healing_error"


class MonitoredDocumentNotFoundError(SelfHealingError):
    status_code, code = 404, "document_not_found"


class SelfHealingScanError(SelfHealingError):
    status_code, code = 503, "self_healing_scan_failed"
