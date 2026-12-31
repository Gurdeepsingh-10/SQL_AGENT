"""New workspace tables; existing application tables do not need ALTERs."""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func
from app.database import Base


class WorkspaceHistory(Base):
    __tablename__ = "workspace_history"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    sql = Column(Text, nullable=False)
    success = Column(Boolean, nullable=False)
    row_count = Column(Integer, default=0, nullable=False)
    elapsed = Column(Float, default=0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedQuery(Base):
    __tablename__ = "workspace_saved_queries"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    sql = Column(Text, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedQueryVersion(Base):
    __tablename__ = "workspace_query_versions"
    __table_args__ = (UniqueConstraint("query_id", "version"),)
    id = Column(Integer, primary_key=True)
    query_id = Column(Integer, ForeignKey("workspace_saved_queries.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    name = Column(String(120), nullable=False)
    sql = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WorkspaceDashboard(Base):
    __tablename__ = "workspace_dashboards"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    definition = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BusinessMetric(Base):
    __tablename__ = "workspace_business_metrics"
    __table_args__ = (UniqueConstraint("connection_id", "name"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=False)
    sql = Column(Text, nullable=False)
