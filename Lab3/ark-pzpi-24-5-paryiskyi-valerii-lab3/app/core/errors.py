"""Domain exceptions and their translation into uniform JSON error responses."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.core.i18n import resolve_locale, translate

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for expected, user-facing errors.

    ``code`` selects a localized message from the catalogue; ``params`` fill its placeholders;
    optional ``details`` (e.g. a list of invalid fields) are returned to the client as they are.
    """

    status_code = status.HTTP_400_BAD_REQUEST
    code = "bad_request"

    def __init__(self, code: str | None = None, details: object = None, **params: object) -> None:
        super().__init__(code or self.code)
        self.code = code or self.code
        self.details = details
        self.params = params


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class AuthenticationError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "not_authenticated"


class PermissionDeniedError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"


class ValidationFailedError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "validation_error"


def _error_body(code: str, message: str, details: object = None) -> dict:
    body: dict = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return body


def register_exception_handlers(app: FastAPI) -> None:
    """Attach handlers so every error has the shape ``{"error": {"code", "message", "details?"}}``."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        locale = resolve_locale(request.headers.get("accept-language"))
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == status.HTTP_401_UNAUTHORIZED else None
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, translate(exc.code, locale, **exc.params), exc.details),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        locale = resolve_locale(request.headers.get("accept-language"))
        details = [{"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]} for err in exc.errors()]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_body("validation_error", translate("validation_error", locale), details),
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
        # Last line of defence: services validate references first, the DB constraints guarantee consistency.
        locale = resolve_locale(request.headers.get("accept-language"))
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or "unknown"
        logger.warning("Integrity error on constraint %s", constraint)
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_error_body("conflict", translate("conflict", locale, detail=constraint)),
        )
