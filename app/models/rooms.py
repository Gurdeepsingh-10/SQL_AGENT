"""Shared workspaces are metadata-only; database secrets remain with their owner."""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func
from app.database import Base


class PlaygroundRoom(Base):
    __tablename__ = "playground_rooms"
    __table_args__ = (UniqueConstraint("owner_id", "request_key"),)
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id = Column(Integer, ForeignKey("user_connections.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_fingerprint = Column(String(64), nullable=False)
    name = Column(String(120), nullable=False)
    allow_ai = Column(Boolean, nullable=False, default=False)
    request_key = Column(String(64))
    draft_sql = Column(Text, nullable=False, default="SELECT 1;")
    draft_version = Column(Integer, nullable=False, default=1)
    edited_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RoomMember(Base):
    __tablename__ = "playground_room_members"
    room_id = Column(Integer, ForeignKey("playground_rooms.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    role = Column(String(16), nullable=False)


class RoomInvite(Base):
    __tablename__ = "playground_room_invites"
    token_hash = Column(String(64), primary_key=True)
    room_id = Column(Integer, ForeignKey("playground_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(16), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    used_by = Column(Integer, ForeignKey("users.id"), nullable=True)


class RoomTurn(Base):
    __tablename__ = "playground_room_turns"
    id = Column(Integer, primary_key=True)
    room_id = Column(Integer, ForeignKey("playground_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    kind = Column(String(16), nullable=False, default="assistant")
    question = Column(Text, nullable=False)
    reply = Column(Text, nullable=False)
    sql = Column(Text)
    intent = Column(String(32))
    success = Column(Boolean, nullable=False)
    requires_confirmation = Column(Boolean, nullable=False, default=False)
    risk = Column(String(16))
    row_count = Column(Integer, nullable=False, default=0)
    elapsed = Column(Float, nullable=False, default=0)
    provider_mode = Column(String(16), nullable=False, default="none")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
