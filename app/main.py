"""
Main FastAPI application entry point.
"""

from pathlib import Path
from fastapi import FastAPI, Request, Depends, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.core.static_assets import CompressedStaticFiles
from sqlalchemy import text
from app.config import settings
from app.database import init_db
from app.api.deps import require_metrics_access
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from app.core.middleware import log_requests_middleware, error_handler_middleware, setup_cors, BodyLimitMiddleware
from app.api.routes import auth, agent, connections, dashboard, workspace, analytics, files, mutations, providers, api_keys, teams, jobs, settings as account_settings, rooms
from app.utils.logger import get_logger
from app.utils.redact import redact_database_url

# ── Rate Limiting ─────────────────────────────────────────────────────────
try:
    from slowapi import Limiter, _rate_limit_exceeded_handler
    from slowapi.util import get_remote_address
    from slowapi.errors import RateLimitExceeded
    limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
    _RATE_LIMIT_AVAILABLE = True
except ImportError:
    limiter = None
    _RATE_LIMIT_AVAILABLE = False

logger = get_logger(__name__)

# Create FastAPI application
app = FastAPI(
    title=settings.APP_NAME,
    description="AI-powered SQL Agent that enables non-technical users to interact with databases using natural language",
    version="2.0.0-dev",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Attach rate limiter state and error handler
if _RATE_LIMIT_AVAILABLE:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Setup CORS
setup_cors(app)

# Add middleware
app.middleware("http")(log_requests_middleware)
app.middleware("http")(error_handler_middleware)
app.add_middleware(BodyLimitMiddleware)

# Include routers
app.include_router(auth.router)
app.include_router(workspace.router)
app.include_router(analytics.router)
app.include_router(files.router)
app.include_router(mutations.router)
app.include_router(providers.router)
app.include_router(api_keys.router)
app.include_router(teams.router)
app.include_router(account_settings.router)
app.include_router(rooms.router)
app.include_router(jobs.router)
app.include_router(agent.router)
app.include_router(connections.router)  # Already has /connections prefix
app.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])

# Serve the built React app on the same origin as the API. Keep the legacy
# UI accessible during migration; a backend-only checkout remains usable.
STATIC_DIR = Path(__file__).resolve().parent / "static"
WORKSPACE_DIST = STATIC_DIR / "workspace"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
if WORKSPACE_DIST.is_dir():
    app.mount("/workspace-assets", CompressedStaticFiles(directory=WORKSPACE_DIST), name="workspace-assets")


@app.get("/")
async def read_index():
    index = WORKSPACE_DIST / "index.html"
    if index.is_file():
        return FileResponse(index, headers={
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; worker-src 'self'",
            "Cache-Control": "no-store",
        })
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/legacy", include_in_schema=False)
async def legacy_index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(_admin=Depends(require_metrics_access)):
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    path = WORKSPACE_DIST / "sw.js"
    if not path.is_file():
        raise HTTPException(404, "Frontend is not built")
    return FileResponse(path, media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.on_event("startup")
async def startup_event():
    """
    Application startup event.
    Initialize database and perform startup tasks.
    """
    logger.info("Starting AI SQL Agent application...")
    
    from app.core.tracing import start_tracing
    start_tracing()
    # Initialize database (create tables)
    init_db()
    logger.info("Database initialized")
    
    # Warm up database connection pool
    try:
        from app.database import engine
        print("Warming up database connection pool...")
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Database connection pool warmed up")
    except Exception as e:
        logger.warning("Internal database warmup failed (%s)", type(e).__name__)
    
    # Log configuration
    logger.info(f"Database URL: {redact_database_url(settings.DATABASE_URL)}")
    logger.info(f"Debug mode: {settings.DEBUG}")
    logger.info(f"Write operations enabled: {settings.ENABLE_WRITE_OPERATIONS}")
    logger.info(f"Delete operations enabled: {settings.ENABLE_DELETE_OPERATIONS}")
    logger.info(f"DDL operations enabled: {settings.ENABLE_DDL_OPERATIONS}")
    
    logger.info("Application startup complete")


@app.on_event("shutdown")
async def shutdown_event():
    """
    Application shutdown event.
    Cleanup resources.
    """
    logger.info("Shutting down AI SQL Agent application...")
    from app.core.tracing import stop_tracing
    stop_tracing()
    try:
        from app.database import engine
        from app.core.connection_manager import connection_manager
        connection_manager.close_all_connections()
        engine.dispose()
        logger.info("Database engines disposed")
    except Exception as e:
        logger.warning("Engine cleanup failed (%s)", type(e).__name__)


    return {
        "message": "AI SQL Agent API",
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "frontend": "/"
    }


@app.get("/health", tags=["Root"])
async def health_check():
    """
    Health check endpoint.
    """
    from app.database import engine
    from starlette.concurrency import run_in_threadpool

    def check_database():
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    try:
        await run_in_threadpool(check_database)
        from app.core.distributed import check_redis
        await run_in_threadpool(check_redis)
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "dependencies": "unavailable"})
    return {"status": "healthy", "database": "connected"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        reload=settings.DEBUG
    )
