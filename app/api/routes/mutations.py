"""Server-bound write approvals. No AI path uses this router."""
from datetime import timedelta
import secrets
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlglot.errors import SqlglotError
from app.api.deps import get_current_user
from app.api.routes.workspace import _owned_connection, SQLRequest
from app.config import settings
from app.core.connection_manager import connection_manager
from app.core.mutations import write_target, validate_mutation_plan, execute_mutation, MAX_AFFECTED_ROWS
from app.core.sessions import digest, utc_now
from app.database import get_db
from app.models.user import User
from app.models.workspace import WriteCredential, MutationApproval, AssistantTurn

router = APIRouter(prefix="/mutations", tags=["Approved SQL writes"])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_url: str = Field(min_length=1, max_length=4096)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=30, max_length=128)


def _credential(db, user, connection_id):
    return db.query(WriteCredential).filter_by(user_id=user.id, connection_id=connection_id).first()


def _target(connection, url):
    try:
        read_url = connection_manager.decrypt_connection_url(connection.connection_url)
        return write_target(read_url, url)
    except Exception:
        raise HTTPException(422, "Write target rejected by operator or database target policy") from None


def _local_target(connection):
    """Only an operator-allowlisted local SQLite file can reuse its read URL."""
    try:
        from sqlalchemy.engine import make_url
        url = connection_manager.decrypt_connection_url(connection.connection_url)
        if make_url(url).get_backend_name() == "sqlite":
            write_target(url, url)
            return url
    except Exception:
        pass
    return None


@router.post("/{connection_id}/enable-local")
def enable_local(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    url = _local_target(connection)
    if url is None:
        raise HTTPException(403, "Local SQLite changes are not enabled for this database")
    return configure(connection_id, Credentials(connection_url=url), user, db)


@router.get("/{connection_id}/status")
def status(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    return {"local_setup_available": _local_target(connection) is not None, "enabled": settings.ENABLE_SQL_MUTATIONS, "configured": _credential(db, user, connection_id) is not None,
            "administrator": user.role == "admin", "max_affected_rows": MAX_AFFECTED_ROWS}


@router.put("/{connection_id}/credentials")
def configure(connection_id: int, request: Credentials, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    _target(connection, request.connection_url)
    row = _credential(db, user, connection_id)
    encrypted = connection_manager.encrypt_connection_url(request.connection_url)
    revision = secrets.token_hex(16)
    if row:
        row.encrypted_url, row.revision = encrypted, revision
    else:
        db.add(WriteCredential(connection_id=connection.id, user_id=user.id, encrypted_url=encrypted, revision=revision))
    db.commit()
    return {"configured": True}


@router.delete("/{connection_id}/credentials", status_code=204)
def revoke(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    db.query(WriteCredential).filter_by(user_id=user.id, connection_id=connection_id).delete()
    db.commit()


def _validated(sql, dialect, user):
    try:
        return validate_mutation_plan(sql, dialect, user.role == "admin")
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except (ValueError, SqlglotError):
        raise HTTPException(422, "Mutation is unsupported or blocked by policy") from None


@router.post("/{connection_id}/preview")
def preview(connection_id: int, request: SQLRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    row = _credential(db, user, connection_id)
    if not row:
        raise HTTPException(409, "Configure separate write credentials first")
    url, _ = _target(connection, connection_manager.decrypt_connection_url(row.encrypted_url))
    canonical, risk, kind = _validated(request.sql, url.get_backend_name(), user)
    db.query(MutationApproval).filter_by(user_id=user.id, connection_id=connection_id, status="pending").filter(
        MutationApproval.expires_at <= utc_now()).update({"status": "expired"}, synchronize_session=False)
    if db.query(MutationApproval).filter_by(user_id=user.id, connection_id=connection_id, status="pending").count() >= 10:
        raise HTTPException(429, "Too many outstanding write previews")
    token = secrets.token_urlsafe(32)
    db.add(MutationApproval(token_hash=digest(token), user_id=user.id, connection_id=connection_id,
                            credential_revision=row.revision, read_fingerprint=digest(connection.connection_url),
                            sql=canonical, kind=kind, risk=risk, status="pending",
                            expires_at=utc_now() + timedelta(minutes=2)))
    db.commit()
    return {"token": token, "sql": canonical, "risk": risk, "kind": kind, "expires_in": 120,
            "warning": "Review the exact change. This preview does not execute or estimate affected rows. Data changes affecting more than 1000 rows roll back as a unit; schema changes can alter or remove entire objects."}


@router.post("/{connection_id}/execute")
def confirm(connection_id: int, request: Confirmation, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    credential = _credential(db, user, connection_id)
    approval = db.query(MutationApproval).filter_by(token_hash=digest(request.token), connection_id=connection_id,
                                                     user_id=user.id, status="pending").first()
    if (not credential or not approval or approval.expires_at <= utc_now()
            or approval.credential_revision != credential.revision
            or approval.read_fingerprint != digest(connection.connection_url)):
        raise HTTPException(409, "Approval is expired, used or stale")
    url, args = _target(connection, connection_manager.decrypt_connection_url(credential.encrypted_url))
    sql, _, kind = _validated(approval.sql, url.get_backend_name(), user)
    if sql != approval.sql or kind != approval.kind:
        raise HTTPException(409, "Approval is stale")
    # Atomically consume before any target work. Never retry an ambiguous commit.
    claimed = db.query(MutationApproval).filter_by(id=approval.id, status="pending").filter(
        MutationApproval.expires_at > utc_now()).update({"status": "executing"}, synchronize_session=False)
    if claimed != 1:
        db.rollback()
        raise HTTPException(409, "Approval already consumed")
    approval_id = approval.id
    db.commit()
    try:
        result = execute_mutation(url, args, sql, kind)
    except Exception:
        db.query(MutationApproval).filter_by(id=approval_id).update({"status": "failed_or_unknown"})
        db.commit()
        raise HTTPException(422, "Mutation failed or commit outcome is uncertain. Inspect the target before retrying.") from None
    from app.core.distributed import invalidate_schema
    invalidate_schema(user.id, connection_id, connection.connection_url)
    connection_manager.close_connection(connection_id)
    db.query(MutationApproval).filter_by(id=approval_id).update({"status": "committed", "affected_rows": result["affected_rows"]})
    if db.query(AssistantTurn).filter_by(user_id=user.id, connection_id=connection_id, sql=sql, requires_confirmation=True).first():
        db.add(AssistantTurn(user_id=user.id, connection_id=connection_id, question="Database change approved",
                             reply="The reviewed change was committed successfully.", sql=sql, intent="APPROVED_CHANGE",
                             success=True, row_count=result["affected_rows"], elapsed=0, provider_mode="approval"))
    db.commit()
    return result


@router.get("/{connection_id}/audit")
def audit(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    rows = db.query(MutationApproval).filter_by(user_id=user.id, connection_id=connection_id).order_by(MutationApproval.id.desc()).limit(100)
    return [{"id": r.id, "kind": r.kind, "risk": r.risk, "sql": r.sql, "status": r.status,
             "affected_rows": r.affected_rows, "created_at": r.created_at} for r in rows]
