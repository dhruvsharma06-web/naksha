"""The contract's error shape, used by every endpoint: {error: {code, message, retryable}}."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


def error_body(code: str, message: str, retryable: bool) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": retryable}


def error_response(status: int, code: str, message: str, retryable: bool) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": error_body(code, message, retryable)})


class ApiError(Exception):
    """Raise from a route or job; the app turns it into the contract's error shape."""

    def __init__(self, status: int, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable

    def body(self) -> dict[str, Any]:
        return error_body(self.code, self.message, self.retryable)


def not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def not_implemented(what: str) -> ApiError:
    return ApiError(501, "not_implemented", f"{what} is not implemented yet")
