"""Collaborative, membership-scoped read/AI playgrounds with versioned drafts."""
import hashlib
import secrets
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.api.routes.workspace import SQLRequest, _owned_connection, _engine, connection_schema
from app.core.agent.executor import SQLExecutor
from app.core.analytics import suggest_chart
from app.core.sessions import digest, utc_now
from app.core.sql_guard import MAX_SQL_LENGTH
from app.database import get_db
from app.models.rooms import PlaygroundRoom, RoomMember, RoomInvite, RoomTurn
from app.models.user import User
from app.models.user_connection import UserConnection
from app.models.preferences import AccountPreferences

router = APIRouter(prefix="/rooms", tags=["Shared playgrounds"])


class RoomCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    connection_id: int = Field(ge=1)
    share_read_access: Literal[True]
    allow_ai: bool = False


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)
    expected_version: int = Field(ge=1)


class InviteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["editor", "viewer"]


class InviteJoin(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    token: str = Field(min_length=30, max_length=128)


class RoomNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)


def fingerprint(connection):
    return hashlib.sha256(connection.connection_url.encode()).hexdigest()


def room_access(db, user, room_id, permission="view"):
    member = db.get(RoomMember, (room_id, user.id))
    room = db.get(PlaygroundRoom, room_id)
    if not room or not member:
        raise HTTPException(404, "Room not found")
    if permission == "owner" and room.owner_id != user.id:
        raise HTTPException(403, "Only the room owner can do that")
    if permission == "edit" and member.role not in {"owner", "editor"}:
        raise HTTPException(403, "An editor or owner is required")
    conn = db.query(UserConnection).filter_by(id=room.connection_id, user_id=room.owner_id, is_active=True).first()
    owner = db.query(User.id).filter_by(id=room.owner_id, is_active=True).first()
    if not conn or not owner or fingerprint(conn) != room.connection_fingerprint:
        raise HTTPException(409, "The shared connection changed or is unavailable. Ask the owner to recreate the room.")
    return room, member, conn


def room_payload(room, member, conn):
    return {"id": room.id, "name": room.name, "role": member.role,
            "connection_name": conn.connection_name, "allow_ai": room.allow_ai,
            "draft_sql": room.draft_sql, "draft_version": room.draft_version,
            "edited_by": room.edited_by, "created_at": room.created_at}


@router.get("")
def list_rooms(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(PlaygroundRoom, RoomMember, UserConnection).join(
        RoomMember, RoomMember.room_id == PlaygroundRoom.id).join(
        UserConnection, UserConnection.id == PlaygroundRoom.connection_id).filter(
        RoomMember.user_id == user.id).order_by(PlaygroundRoom.id.desc()).limit(100).all()
    return [{"id": r.id, "name": r.name, "role": m.role, "connection_name": c.connection_name,
             "available": c.is_active and fingerprint(c) == r.connection_fingerprint, "allow_ai": r.allow_ai} for r,m,c in rows]


@router.post("", status_code=201)
def create_room(request: RoomCreate, idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = _owned_connection(db, user, request.connection_id)
    key = digest(idempotency_key) if idempotency_key else None
    def replay():
        if key:
            row = db.query(PlaygroundRoom).filter_by(owner_id=user.id, request_key=key).first()
            if row:
                if (row.name, row.connection_id, row.allow_ai, row.connection_fingerprint) != (request.name, conn.id, request.allow_ai, fingerprint(conn)):
                    raise HTTPException(409, "Idempotency key already used for another request")
                return room_payload(row, db.get(RoomMember, (row.id, user.id)), conn)
    existing = replay()
    if existing:
        return existing
    if db.query(PlaygroundRoom.id).filter_by(owner_id=user.id).count() >= 20:
        raise HTTPException(409, "Room limit reached")
    room = PlaygroundRoom(owner_id=user.id, connection_id=conn.id, connection_fingerprint=fingerprint(conn),
                          name=request.name, allow_ai=request.allow_ai, edited_by=user.id, request_key=key)
    db.add(room)
    try:
        db.flush()
        db.add(RoomMember(room_id=room.id, user_id=user.id, role="owner"))
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = replay()
        if existing:
            return existing
        raise HTTPException(409, "Room creation conflict") from None
    return room_payload(room, db.get(RoomMember, (room.id, user.id)), conn)


@router.get("/{room_id}")
def get_room(room_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room, member, conn = room_access(db, user, room_id)
    rows = db.query(RoomMember, User, AccountPreferences).join(User, User.id == RoomMember.user_id).outerjoin(
        AccountPreferences, AccountPreferences.user_id == User.id).filter(RoomMember.room_id == room_id).order_by(RoomMember.role, User.id).limit(30).all()
    data = room_payload(room, member, conn)
    if member.role == "owner":
        data["connection_id"] = conn.id
    data["members"] = [{"user_id": u.id, "name": (p.display_name if p and p.display_name else u.username), "role": m.role} for m,u,p in rows]
    return data


@router.put("/{room_id}/draft")
def save_draft(room_id: int, request: Draft, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room, _, _ = room_access(db, user, room_id, "edit")
    changed = db.query(PlaygroundRoom).filter_by(id=room.id, draft_version=request.expected_version).update(
        {"draft_sql": request.sql, "draft_version": PlaygroundRoom.draft_version + 1, "edited_by": user.id}, synchronize_session=False)
    if changed != 1:
        db.rollback()
        raise HTTPException(409, "Someone else updated this draft. Reload the room version before publishing.")
    db.commit()
    return {"draft_sql": request.sql, "draft_version": request.expected_version + 1, "edited_by": user.id}


@router.post("/{room_id}/invites", status_code=201)
def invite(room_id: int, request: InviteCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room_access(db, user, room_id, "owner")
    db.query(RoomInvite).filter(RoomInvite.room_id == room_id, RoomInvite.expires_at <= utc_now()).delete()
    if db.query(RoomInvite).filter_by(room_id=room_id, used_by=None).count() >= 10:
        raise HTTPException(409, "Too many outstanding invitations")
    token = secrets.token_urlsafe(32)
    row = RoomInvite(token_hash=digest(token), room_id=room_id, role=request.role, expires_at=utc_now()+timedelta(minutes=30))
    db.add(row)
    db.commit()
    return {"token": token, "role": request.role, "expires_at": row.expires_at}


@router.post("/join")
def join(request: InviteJoin, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    invite = db.get(RoomInvite, digest(request.token))
    if not invite or invite.expires_at <= utc_now() or invite.used_by is not None:
        raise HTTPException(404, "Invitation is invalid, expired or already used")
    room = db.query(PlaygroundRoom).filter_by(id=invite.room_id).with_for_update().first()
    if not room:
        raise HTTPException(404, "Invitation is unavailable")
    conn = db.query(UserConnection).filter_by(id=room.connection_id, user_id=room.owner_id, is_active=True).first()
    if not conn or not db.query(User.id).filter_by(id=room.owner_id, is_active=True).first() or fingerprint(conn) != room.connection_fingerprint:
        raise HTTPException(409, "Room connection is unavailable")
    existing = db.get(RoomMember, (room.id, user.id))
    if existing:
        return {"id": room.id, "role": existing.role}
    if db.query(RoomMember).filter_by(room_id=room.id).count() >= 20:
        raise HTTPException(409, "Room is full")
    changed = db.query(RoomInvite).filter_by(token_hash=invite.token_hash, used_by=None).filter(
        RoomInvite.expires_at > utc_now()).update({"used_by": user.id}, synchronize_session=False)
    if changed != 1:
        db.rollback()
        raise HTTPException(409, "Invitation was already used")
    db.add(RoomMember(room_id=room.id, user_id=user.id, role=invite.role))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Membership conflict") from None
    return {"id": room.id, "role": invite.role}


@router.put("/{room_id}/members/{member_id}")
def change_member_role(room_id: int, member_id: int, request: InviteCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room, _, _ = room_access(db, user, room_id, "owner")
    if member_id == room.owner_id:
        raise HTTPException(409, "Owner role cannot be changed")
    member = db.get(RoomMember, (room_id, member_id))
    if not member:
        raise HTTPException(404, "Member not found")
    member.role = request.role
    db.commit()
    return {"role": member.role}


@router.delete("/{room_id}/invites", status_code=204)
def revoke_invitations(room_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room_access(db, user, room_id, "owner")
    db.query(RoomInvite).filter_by(room_id=room_id, used_by=None).delete()
    db.commit()


@router.delete("/{room_id}/members/{member_id}", status_code=204)
def remove_member(room_id: int, member_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room, _, _ = room_access(db, user, room_id)
    if member_id == room.owner_id:
        raise HTTPException(409, "The owner cannot leave; close the room instead")
    if member_id != user.id and user.id != room.owner_id:
        raise HTTPException(403, "Only the owner can remove another member")
    db.query(RoomMember).filter_by(room_id=room_id, user_id=member_id).delete()
    db.commit()


@router.delete("/{room_id}", status_code=204)
def close_room(room_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Closing a stale room must remain possible even if the target changed.
    room = db.query(PlaygroundRoom).filter_by(id=room_id, owner_id=user.id).first()
    if not room:
        raise HTTPException(404, "Room not found")
    for model in (RoomInvite, RoomTurn, RoomMember):
        db.query(model).filter_by(room_id=room_id).delete()
    db.delete(room)
    db.commit()


@router.get("/{room_id}/schema")
def schema(room_id: int, page: int = Query(1, ge=1, le=10000), limit: int = Query(100, ge=1, le=100),
           q: str = Query("", max_length=120), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room, _, conn = room_access(db, user, room_id)
    return connection_schema(conn, room.owner_id, page, limit, q)


@router.get("/{room_id}/turns")
def turns(room_id: int, before: int | None = Query(None, ge=1), limit: int = Query(40, ge=1, le=100),
          user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room_access(db, user, room_id)
    q = db.query(RoomTurn, User, AccountPreferences).join(User, User.id == RoomTurn.author_id).outerjoin(
        AccountPreferences, AccountPreferences.user_id == User.id).filter(RoomTurn.room_id == room_id)
    if before:
        q = q.filter(RoomTurn.id < before)
    rows = q.order_by(RoomTurn.id.desc()).limit(limit).all()
    return [{"id": r.id, "author_id": r.author_id, "author": p.display_name if p and p.display_name else u.username,
             "kind": r.kind, "question": r.question, "message": r.reply, "generated_sql": r.sql, "success": r.success,
             "requires_confirmation": r.requires_confirmation, "confirmation_risk": r.risk, "result_count": r.row_count,
             "execution_time": r.elapsed, "created_at": r.created_at} for r,u,p in reversed(rows)]


@router.post("/{room_id}/notes", status_code=201)
def note(room_id: int, request: RoomNote, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    room_access(db, user, room_id, "edit")
    row = RoomTurn(room_id=room_id, author_id=user.id, kind="note", question=request.text, reply="", success=True)
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.post("/{room_id}/query")
def run_query(room_id: int, request: SQLRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _, _, conn = room_access(db, user, room_id, "edit")
    result = SQLExecutor(_engine(conn)).execute_query(request.sql, max_rows=request.max_rows)
    db.expire_all()
    room_access(db, user, room_id, "edit")
    row = RoomTurn(room_id=room_id, author_id=user.id, kind="query", question="Ran a read-only SQL query",
                   reply=f"Returned {result['row_count']} rows." if result["success"] else "Query failed or was blocked by the read-only policy.",
                   sql=request.sql, success=result["success"], row_count=result["row_count"], elapsed=result["execution_time"])
    db.add(row)
    db.commit()
    if result["success"]:
        result["chart"] = suggest_chart(result)
    return result
