from datetime import date

from services.governance_exceptions import GovernanceValidationError


class EffectiveDateService:
    @staticmethod
    def validate(effective_date: date | None, expiry_date: date | None) -> None:
        if effective_date and expiry_date and expiry_date < effective_date:
            raise GovernanceValidationError("expiry_date cannot be before effective_date")

    @staticmethod
    def is_effective(effective_date: date | None, today: date | None = None) -> bool:
        return effective_date is not None and effective_date <= (today or date.today())
