"""Доменные ошибки банка. Превращаются в JSON {"error": {...}} единым обработчиком."""
from typing import Any


class BankError(Exception):
    status_code = 400
    code = "bank_error"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class NotFound(BankError):
    status_code = 404
    code = "not_found"


class InsufficientFunds(BankError):
    status_code = 409
    code = "insufficient_funds"


class InvalidState(BankError):
    status_code = 409
    code = "invalid_state"


class InvalidToken(BankError):
    status_code = 403
    code = "invalid_confirmation_token"


class ValidationFailed(BankError):
    status_code = 422
    code = "validation_failed"
