"""
Middleware for error handling, logging, and CORS.
"""

from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.utils.logger import get_logger
import time
from uuid import uuid4
from opentelemetry.trace import Status, StatusCode, SpanKind
from app.core.tracing import tracer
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
    start_time = time.perf_counter()
    request_id = uuid4().hex
    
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

    area = request_area(request.url.path)
    method = request.method if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "OTHER"
    # Avoid auto-instrumentation of request headers, query strings or SQL.
    with tracer().start_as_current_span(f"{method} {area}", kind=SpanKind.SERVER,
                                        record_exception=False, set_status_on_exception=False) as span:
        span.set_attribute("http.request.method", method)
        span.set_attribute("sql_agent.area", area)
        response = await call_next(request)
        span.set_attribute("http.response.status_code", response.status_code)
        if response.status_code >= 500:
            span.set_status(Status(StatusCode.ERROR))
        context = span.get_span_context()
        trace_id = format(context.trace_id, "032x") if context.is_valid else None
    process_time = time.perf_counter() - start_time
    HTTP_REQUESTS.labels(area, method, str(response.status_code // 100) + "xx").inc()
    HTTP_DURATION.labels(area, method).observe(process_time)
    # Log response
    logger.info("http_request_completed", extra={"request_id": request_id, "trace_id": trace_id, "area": area, "method": method, "status": response.status_code, "duration_ms": round(process_time * 1000, 2)})
    
    # Add custom header with processing time
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time"] = str(process_time)
    
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith(("/auth", "/agent", "/connections", "/dashboard", "/workspace/", "/analytics", "/settings", "/rooms", "/files", "/mutations", "/providers", "/api-keys", "/teams", "/jobs", "/metrics")):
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


class BodyLimitMiddleware:
    """Bound request bodies before routing, including chunked uploads."""
    def __init__(self, app, max_bytes=3 * 1024 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            return await self.app(scope, receive, send)
        chunks = bytearray()
        headers = dict(scope.get("headers", []))
        raw_length = headers.get(b"content-length")
        if raw_length is not None:
            try:
                if int(raw_length) < 0:
                    raise ValueError()
                if int(raw_length) > self.max_bytes:
                    return await JSONResponse({"detail": "Request body too large"}, status_code=413)(scope, receive, send)
            except ValueError:
                return await JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)(scope, receive, send)
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            data = event.get("body", b"")
            if len(chunks) + len(data) > self.max_bytes:
                return await JSONResponse({"detail": "Request body too large"}, status_code=413)(scope, receive, send)
            chunks.extend(data)
            if not event.get("more_body", False):
                break
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(chunks), "more_body": False}
            return await receive()
        await self.app(scope, replay, send)
