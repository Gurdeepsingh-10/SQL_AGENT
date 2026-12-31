"""
Middleware for error handling, logging, and CORS.
"""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.utils.logger import get_logger
import time
from threading import RLock
from cachetools import TTLCache
from app.core.metrics import HTTP_REQUESTS, HTTP_DURATION, request_area

_rate_lock = RLock()
_auth_attempts = TTLCache(maxsize=4096, ttl=60)
_AUTH_LIMIT = 12

logger = get_logger(__name__)


async def log_requests_middleware(request: Request, call_next):
    """
    Middleware to log all incoming requests and their processing time.
    """
    start_time = time.time()
    
    # Log request
    logger.info(f"Request: {request.method} {request.url.path}")
    
    # Basic per-peer auth rate limit without trusting arbitrary forwarded headers.
    if ((request.method == "POST" and request.url.path in {"/auth/login", "/auth/session/login", "/auth/register"})
            or (request.method == "GET" and request.url.path in {"/auth/google/login", "/auth/github/login"})):
        key = request.client.host if request.client else "unknown"
        from starlette.concurrency import run_in_threadpool
        from app.core.distributed import rate_limit
        try:
            distributed = await run_in_threadpool(rate_limit, key, _AUTH_LIMIT, 60)
        except Exception:
            return JSONResponse(status_code=503, content={"detail": "Authentication service temporarily unavailable"},
                                headers={"Cache-Control": "no-store"})
        if distributed is False:
            return JSONResponse(status_code=429, content={"detail": "Too many authentication attempts"},
                                headers={"Retry-After": "60", "Cache-Control": "no-store"})
        if distributed is None:
            with _rate_lock:
                count, reset = _auth_attempts.get(key, (0, time.monotonic() + 60))
                if reset <= time.monotonic():
                    count, reset = 0, time.monotonic() + 60
                if count >= _AUTH_LIMIT:
                    return JSONResponse(status_code=429, content={"detail": "Too many authentication attempts"},
                                        headers={"Retry-After": str(max(1, int(reset - time.monotonic()))), "Cache-Control": "no-store"})
                _auth_attempts[key] = (count + 1, reset)

    # Process request
    response = await call_next(request)
    
    # Calculate processing time
    process_time = time.time() - start_time
    
    area = request_area(request.url.path)
    method = request.method if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "OTHER"
    HTTP_REQUESTS.labels(area, method, str(response.status_code // 100) + "xx").inc()
    HTTP_DURATION.labels(area, method).observe(process_time)
    # Log response
    logger.info(f"Response: {response.status_code} - Time: {process_time:.3f}s")
    
    # Add custom header with processing time
    response.headers["X-Process-Time"] = str(process_time)
    
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith(("/auth", "/agent", "/connections", "/dashboard", "/workspace", "/analytics", "/files", "/mutations", "/providers", "/api-keys", "/teams", "/jobs")):
        response.headers["Cache-Control"] = "no-store"
    return response


async def error_handler_middleware(request: Request, call_next):
    """
    Global error handler middleware to catch and format exceptions.
    """
    try:
        return await call_next(request)
    except Exception as exc:
        logger.error("Unhandled exception (%s)", type(exc).__name__)
        
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "success": False,
                "message": "An internal error occurred",
                "error": "Internal server error"
            }
        )


def setup_cors(app):
    """
    Configure CORS middleware for the application.
    
    Args:
        app: FastAPI application instance
    """
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
