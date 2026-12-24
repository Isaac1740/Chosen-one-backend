"""CSRF defence (SEC-051, D-04, OQ-48): custom header plus Origin check, no double-submit token.

Every POST/PUT/PATCH/DELETE must carry `X-CSRF-Intent: 1` and an `Origin` header that is in
CORS_ALLOWED_ORIGINS. A cross-site form cannot set the custom header, and a cross-origin
script needs a CORS preflight that only allowed origins pass. Applied uniformly, including
login and accept-invitation.
"""

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings
from app.core.errors import error_response

CSRF_HEADER = "X-CSRF-Intent"
CSRF_HEADER_VALUE = "1"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in UNSAFE_METHODS:
            if request.headers.get(CSRF_HEADER) != CSRF_HEADER_VALUE:
                return error_response(403, "csrf_rejected", "Request rejected.")
            if request.headers.get("origin") not in settings.cors_origins:
                return error_response(403, "csrf_rejected", "Request rejected.")
        return await call_next(request)
