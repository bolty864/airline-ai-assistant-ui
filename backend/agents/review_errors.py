"""Maps Agent 6 exceptions to JSON responses ({"error": code, "detail": message}), like the other agents."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from services.review_exceptions import ReviewError

log = logging.getLogger("aerocomply.review")


def register_review_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ReviewError)
    async def _review_error(_: Request, exc: ReviewError) -> JSONResponse:
        log.warning("review request rejected", extra={"error": exc.code, "detail": str(exc)})
        return JSONResponse(status_code=exc.status_code, content={"error": exc.code, "detail": str(exc)})
