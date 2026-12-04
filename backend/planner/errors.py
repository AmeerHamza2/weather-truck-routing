"""One error envelope for every failure: {"error": {"code", "message", "details"?}}."""

from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class PlannerError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "bad_request"

    def __init__(self, message: str, code: str | None = None, http_status: int | None = None):
        super().__init__(message, code or self.default_code)
        self.error_code = code or self.default_code
        if http_status:
            self.status_code = http_status


class GeocodeError(PlannerError):
    default_code = "geocode_failed"


class NoRouteError(PlannerError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_code = "no_route"


class UpstreamError(PlannerError):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_code = "upstream_unavailable"


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled error", exc_info=exc)
        return Response(
            {"error": {"code": "internal_error", "message": "Unexpected server error."}},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if isinstance(exc, ValidationError):
        body = {"error": {"code": "invalid_input", "message": "Please check the highlighted fields.", "details": response.data}}
    elif isinstance(exc, PlannerError):
        body = {"error": {"code": exc.error_code, "message": str(exc.detail)}}
    else:
        detail = response.data.get("detail", response.data) if isinstance(response.data, dict) else response.data
        body = {"error": {"code": getattr(exc, "default_code", "error"), "message": str(detail)}}
    response.data = body
    return response
