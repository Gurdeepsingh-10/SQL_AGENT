"""Owner/editor/viewer collaboration on SQL text, never shared DB access."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.api.deps import get_current_user
from app.core.sql_guard import MAX_SQL_LENGTH
from app.database import get_db
from app.models.team import Team, TeamMember, TeamQuery, TeamQueryVersion
from app.models.user import User

router = APIRouter(prefix="/teams", tags=["Teams"])


class TeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int = Field(ge=1)
    role: Literal["editor", "viewer"]


class SharedQuery(TeamRequest):
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)


class QueryUpdate(SharedQuery):
    expected_version: int = Field(ge=1, lt=100)


def _access(db, user, team_id, role=None):
    team = db.get(Team, team_id)
    member = db.query(TeamMember).filter_by(team_id=team_id, user_id=user.id).first()
    if not team or not member:
        raise HTTPException(404, "Team not found")
    if role == "owner" and team.owner_id != user.id or role == "editor" and member.role not in {"owner", "editor"}:
        raise HTTPException(403, "Team permission denied")
    return team, member


def _query(db, team_id, query_id):
    row = db.query(TeamQuery).filter_by(team_id=team_id, id=query_id).first()
    if not row:
        raise HTTPException(404, "Team query not found")
    return row


def _serialize(row):
    return {"id": row.id, "name": row.name, "sql": row.sql, "version": row.version}


@router.get("")
def list_teams(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Team, TeamMember).join(TeamMember, TeamMember.team_id == Team.id).filter(TeamMember.user_id == user.id).limit(100)
    return [{"id": team.id, "name": team.name, "role": member.role} for team, member in rows]


@router.post("", status_code=201)
def create_team(request: TeamRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.query(Team).filter_by(owner_id=user.id).count() >= 10:
        raise HTTPException(409, "Team limit reached")
    team = Team(owner_id=user.id, name=request.name)
    db.add(team)
    db.flush()
    db.add(TeamMember(team_id=team.id, user_id=user.id, role="owner"))
    db.commit()
    db.refresh(team)
    return {"id": team.id, "name": team.name, "role": "owner"}


@router.get("/{team_id}/members")
def members(team_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _access(db, user, team_id)
    rows = db.query(TeamMember, User).join(User, User.id == TeamMember.user_id).filter(TeamMember.team_id == team_id).limit(100)
    return [{"user_id": u.id, "username": u.username, "role": m.role} for m, u in rows]


@router.put("/{team_id}/members")
def add_member(team_id: int, request: Invite, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    team, _ = _access(db, user, team_id, "owner")
    if request.user_id == team.owner_id:
        raise HTTPException(409, "Owner role cannot be changed")
    target = db.get(User, request.user_id)
    if not target or not target.is_active:
        raise HTTPException(404, "Active account not found")
    member = db.query(TeamMember).filter_by(team_id=team_id, user_id=target.id).first()
    if member:
        member.role = request.role
    else:
        if db.query(TeamMember).filter_by(team_id=team_id).count() >= 20:
            raise HTTPException(409, "Member limit reached")
        db.add(TeamMember(team_id=team_id, user_id=target.id, role=request.role))
    db.commit()
    return {"user_id": target.id, "role": request.role}


@router.delete("/{team_id}/members/{member_id}", status_code=204)
def remove_member(team_id: int, member_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    team, _ = _access(db, user, team_id)
    if member_id == team.owner_id:
        raise HTTPException(409, "Owner cannot leave; delete team instead")
    if user.id != member_id and user.id != team.owner_id:
        raise HTTPException(403, "Team permission denied")
    db.query(TeamMember).filter_by(team_id=team_id, user_id=member_id).delete()
    db.commit()


@router.get("/{team_id}/queries")
def queries(team_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _access(db, user, team_id)
    return [_serialize(q) for q in db.query(TeamQuery).filter_by(team_id=team_id).order_by(TeamQuery.id.desc()).limit(100)]


@router.post("/{team_id}/queries", status_code=201)
def create_query(team_id: int, request: SharedQuery, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _access(db, user, team_id, "editor")
    if db.query(TeamQuery).filter_by(team_id=team_id).count() >= 100:
        raise HTTPException(409, "Team query limit reached")
    row = TeamQuery(team_id=team_id, name=request.name, sql=request.sql, version=1)
    db.add(row)
    db.flush()
    db.add(TeamQueryVersion(query_id=row.id, author_id=user.id, name=row.name, sql=row.sql, version=1))
    db.commit()
    db.refresh(row)
    return _serialize(row)


@router.put("/{team_id}/queries/{query_id}")
def update_query(team_id: int, query_id: int, request: QueryUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _access(db, user, team_id, "editor")
    row = _query(db, team_id, query_id)
    version = request.expected_version + 1
    if db.query(TeamQuery).filter_by(id=row.id, team_id=team_id, version=request.expected_version).update(
        {"name": request.name, "sql": request.sql, "version": version}, synchronize_session=False) != 1:
        db.rollback()
        raise HTTPException(409, "Query changed; reload it")
    db.add(TeamQueryVersion(query_id=row.id, author_id=user.id, name=request.name, sql=request.sql, version=version))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Query changed; reload it") from None
    db.refresh(row)
    return _serialize(row)


@router.get("/{team_id}/queries/{query_id}/versions")
def versions(team_id: int, query_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _access(db, user, team_id)
    _query(db, team_id, query_id)
    rows = db.query(TeamQueryVersion).filter_by(query_id=query_id).order_by(TeamQueryVersion.version.desc()).limit(100)
    return [{"version": r.version, "name": r.name, "sql": r.sql, "author_id": r.author_id, "created_at": r.created_at} for r in rows]


@router.delete("/{team_id}", status_code=204)
def delete_team(team_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    team, _ = _access(db, user, team_id, "owner")
    ids = db.query(TeamQuery.id).filter_by(team_id=team_id)
    db.query(TeamQueryVersion).filter(TeamQueryVersion.query_id.in_(ids)).delete(synchronize_session=False)
    db.query(TeamQuery).filter_by(team_id=team_id).delete()
    db.query(TeamMember).filter_by(team_id=team_id).delete()
    db.delete(team)
    db.commit()
