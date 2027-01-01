"""Persistent, owner-scoped read-only work queue."""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from app.database import Base


class ScheduledQuery(Base):
    __tablename__ = "scheduled_queries"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    sql = Column(Text, nullable=False)
    max_rows = Column(Integer, nullable=False, default=500)
    interval_minutes = Column(Integer, nullable=False)
    next_run = Column(DateTime, nullable=False, index=True)
    enabled = Column(Boolean, default=True, nullable=False)


class QueryJob(Base):
    __tablename__ = "query_jobs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    schedule_id = Column(Integer, nullable=True, index=True)
    sql = Column(Text, nullable=False)
    max_rows = Column(Integer, nullable=False, default=500)
    status = Column(String(20), default="queued", nullable=False, index=True)
    created_at = Column(DateTime, nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    row_count = Column(Integer, nullable=True)
    elapsed = Column(Float, nullable=True)
    message = Column(String(200), nullable=True)
