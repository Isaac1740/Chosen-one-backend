import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1 import api_router
from app.core.config import settings
from app.core.csrf import CSRFMiddleware
from app.core.errors import register_exception_handlers
from app.db.session import get_db

logger = logging.getLogger(__name__)

# D-24, OQ-57: no interactive docs or schema in production.
_no_docs = settings.ENVIRONMENT == "production"

app = FastAPI(
    title="TheChosenOne API",
    description="Backend API for TheChosenOne Task Management System",
    version="1.0.0",
    docs_url=None if _no_docs else "/docs",
    redoc_url=None if _no_docs else "/redoc",
    openapi_url=None if _no_docs else "/openapi.json",
)

register_exception_handlers(app)

# SEC-051: added before CORS so CORS stays outermost and its headers reach CSRF rejections.
app.add_middleware(CSRFMiddleware)

# Added after CSRF so that its rejections are marked too.
@app.middleware("http")
async def no_store(request: Request, call_next):
    """API responses are private: no browser, proxy or CDN may keep them."""
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# SEC-056: explicit origin list from settings (never "*"), credentials allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Intent"],
)

app.include_router(api_router)


@app.get("/")
def root():
    return {
        "message": "Welcome to TheChosenOne API",
        "status": "running",
    }


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Liveness plus a database check (NFR-094)."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Health check: database unavailable")
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "database": "unavailable"},
        )
    return {"status": "healthy", "database": "ok"}
