import logging
from collections.abc import Sequence

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic_core import ErrorDetails
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("lipi")


class LipiError(Exception):
    """Every refusal. `code` comes from protocol §11.3 only."""

    def __init__(self, code: str, status: int, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.details = details


def _body(code: str, message: str, details: dict | None) -> dict:
    error = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error}


async def render(request: Request, exc: LipiError) -> JSONResponse:
    return JSONResponse(_body(exc.code, exc.message, exc.details), status_code=exc.status)


def describe(problems: Sequence[ErrorDetails]) -> str:
    """One plain sentence per problem in a Pydantic error list, so the client can fix them all at once."""
    sentences = []
    for problem in problems:
        if problem["type"] == "json_invalid":
            return "The request body is not valid JSON."
        field = ".".join(str(part) for part in problem["loc"] if part != "body")
        sentences.append(f"{field}: {problem['msg']}." if field else f"{problem['msg']}.")
    return " ".join(sentences)


async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(_body("invalid_request", describe(exc.errors()), None), status_code=400)


# protocol §11.3: the code for each status the framework itself may raise
_CODES = {
    401: "authentication_failed",
    403: "forbidden",
    413: "payload_too_large",
    429: "rate_limited",
    503: "unavailable",
}


async def no_route(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code in (404, 405):
        # decision 19: unknown route and wrong method are a malformed request (§11.3 pairs invalid_request with 400)
        message = f"There is no {request.method} {request.url.path} endpoint."
        return JSONResponse(_body("invalid_request", message, None), status_code=400)
    fallback = "invalid_request" if exc.status_code < 500 else "internal_error"
    code = _CODES.get(exc.status_code, fallback)
    return JSONResponse(
        _body(code, str(exc.detail), None),
        status_code=exc.status_code,
        headers=exc.headers,
    )


async def internal(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error method=%s path=%s", request.method, request.url.path)
    return JSONResponse(
        _body("internal_error", "The service failed. Try again later.", None),
        status_code=500,
    )
