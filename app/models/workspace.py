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


class WriteCredential(Base):
    __tablename__ = "workspace_write_credentials"
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    encrypted_url = Column(Text, nullable=False)
    revision = Column(String(32), nullable=False)


class MutationApproval(Base):
    __tablename__ = "workspace_mutation_approvals"
    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    credential_revision = Column(String(32), nullable=False)
    read_fingerprint = Column(String(64), nullable=False)
    sql = Column(Text, nullable=False)
    kind = Column(String(24), nullable=False)
    risk = Column(String(16), nullable=False)
    status = Column(String(24), nullable=False, default="pending")
    affected_rows = Column(Integer, nullable=True)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PersonalLLMKey(Base):
    __tablename__ = "personal_llm_keys"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(20), nullable=False)
    encrypted_key = Column(Text, nullable=False)


class AssistantTurn(Base):
    """Connection-scoped conversation metadata; never stores result rows or API keys."""
    __tablename__ = "assistant_turns"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    question = Column(Text, nullable=False)
    reply = Column(Text, nullable=False)
    sql = Column(Text)
    intent = Column(String(32))
    success = Column(Boolean, nullable=False)
    requires_confirmation = Column(Boolean, nullable=False, default=False)
    risk = Column(String(16))
    row_count = Column(Integer, nullable=False, default=0)
    elapsed = Column(Float, nullable=False, default=0)
    provider_mode = Column(String(16), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
