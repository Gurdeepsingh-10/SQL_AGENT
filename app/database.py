"""
Database connection and session management.
Handles SQLAlchemy engine setup and session creation.
"""

from sqlalchemy import create_engine, Table, Column, String, inspect, select
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.config import settings

# Create SQLAlchemy engine
# For SQLite, we need check_same_thread=False for FastAPI
if settings.DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True
    )
else:
    # For PostgreSQL / Neon serverless pooler
    # pool_pre_ping   : validates connections after Neon cold-starts
    # pool_recycle    : recycle every 5 min to avoid stale connections after Neon auto-pause
    # connect_timeout : give Neon a few extra seconds to wake from a pause
    # pool_size/max_overflow kept low to stay within Neon free-tier connection limits
    engine = create_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=300,
        connect_args={"connect_timeout": 10},
    )

# Create SessionLocal class for database sessions
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for SQLAlchemy models
Base = declarative_base()
SCHEMA_REVISION = "0001_additive_v2"
schema_revisions = Table(
    "sql_agent_schema_revisions", Base.metadata,
    Column("revision", String(64), primary_key=True),
)


def upgrade_metadata(connection):
    """Only additive upgrades; refuse unfamiliar revisions or incompatible old tables."""
    inspector = inspect(connection)
    existing = set(inspector.get_table_names())
    if schema_revisions.name in existing:
        revisions = set(connection.execute(select(schema_revisions.c.revision)).scalars())
        if revisions - {SCHEMA_REVISION}:
            raise RuntimeError("Unsupported metadata schema revision; restore a compatible release")
    else:
        revisions = set()
    for table in Base.metadata.sorted_tables:
        if table.name in existing:
            actual = {column["name"] for column in inspector.get_columns(table.name)}
            if set(table.columns.keys()) - actual:
                raise RuntimeError("Incompatible metadata schema; back up and migrate before starting")
    Base.metadata.create_all(bind=connection)
    if SCHEMA_REVISION not in revisions:
        connection.execute(schema_revisions.insert().values(revision=SCHEMA_REVISION))



def get_db():
    """
    Dependency function to get database session.
    Yields a database session and ensures it's closed after use.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """
    Initialize database by creating all tables.
    Should be called on application startup.
    """
    # Register every model even when invoked outside the API/worker entrypoint.
    from app.models import jobs, preferences, rooms, team, workspace  # noqa: F401
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(273816204)")
        upgrade_metadata(connection)
