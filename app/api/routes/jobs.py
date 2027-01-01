"""Create, schedule, cancel and inspect read-only database jobs."""
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.api.routes.workspace import _owned_connection, _engine, SQLRequest
from app.config import settings
from app.core.jobs import enqueue
from app.core.sessions import utc_now
from app.core.sql_guard import classify_sql_risk
from app.database import get_db
from app.models.jobs import ScheduledQuery, QueryJob
from app.models.user import User

router = APIRouter(prefix="/jobs", tags=["Background jobs"])


class ScheduleRequest(SQLRequest):
    name: str = Field(min_length=1, max_length=120)
    interval_minutes: int = Field(ge=5, le=10080)


class ScheduleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _enabled():
    if not settings.ENABLE_BACKGROUND_JOBS:
        raise HTTPException(409, "Background jobs are disabled by the operator")


def _validate(db, user, connection_id, sql):
    engine = _engine(_owned_connection(db, user, connection_id))
    if classify_sql_risk(sql, engine.dialect.name)[0] != "SAFE":
        raise HTTPException(422, "Only read-only SQL can be queued")


@router.get("/{connection_id}")
def list_jobs(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    rows = db.query(QueryJob).filter_by(user_id=user.id, connection_id=connection_id).order_by(QueryJob.id.desc()).limit(100)
    return {"enabled": settings.ENABLE_BACKGROUND_JOBS, "jobs": [
        {"id": r.id, "schedule_id": r.schedule_id, "status": r.status, "row_count": r.row_count, "elapsed": r.elapsed,
         "message": r.message, "created_at": r.created_at, "finished_at": r.finished_at} for r in rows]}


@router.post("/{connection_id}", status_code=202)
def submit(connection_id: int, request: SQLRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _enabled()
    _validate(db, user, connection_id, request.sql)
    job = enqueue(db, user.id, connection_id, request.sql, max_rows=request.max_rows)
    if not job:
        raise HTTPException(429, "Pending job limit reached")
    db.commit()
    db.refresh(job)
    return {"id": job.id, "status": job.status}


@router.delete("/{connection_id}/{job_id}", status_code=204)
def cancel(connection_id: int, job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    changed = db.query(QueryJob).filter_by(id=job_id, user_id=user.id, connection_id=connection_id, status="queued").update(
        {"status": "cancelled", "finished_at": utc_now()}, synchronize_session=False)
    if not changed:
        raise HTTPException(409, "Job is missing or already started")
    db.commit()


def _schedule(row):
    return {"id": row.id, "name": row.name, "sql": row.sql, "enabled": row.enabled,
            "interval_minutes": row.interval_minutes, "next_run": row.next_run}


@router.get("/{connection_id}/schedules")
def schedules(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    return [_schedule(row) for row in db.query(ScheduledQuery).filter_by(user_id=user.id, connection_id=connection_id).limit(100)]


@router.post("/{connection_id}/schedules", status_code=201)
def schedule(connection_id: int, request: ScheduleRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _enabled()
    _validate(db, user, connection_id, request.sql)
    if db.query(ScheduledQuery).filter_by(user_id=user.id).count() >= 20:
        raise HTTPException(409, "Schedule limit reached")
    row = ScheduledQuery(user_id=user.id, connection_id=connection_id, name=request.name, sql=request.sql, max_rows=request.max_rows,
                         interval_minutes=request.interval_minutes, next_run=utc_now() + timedelta(minutes=request.interval_minutes), enabled=True)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _schedule(row)


@router.put("/{connection_id}/schedules/{schedule_id}")
def set_schedule(connection_id: int, schedule_id: int, request: ScheduleUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    row = db.query(ScheduledQuery).filter_by(id=schedule_id, user_id=user.id, connection_id=connection_id).first()
    if not row:
        raise HTTPException(404, "Schedule not found")
    if request.enabled:
        _enabled()
        row.next_run = utc_now() + timedelta(minutes=row.interval_minutes)
    row.enabled = request.enabled
    if not row.enabled:
        db.query(QueryJob).filter_by(schedule_id=row.id, status="queued", user_id=user.id).update(
            {"status": "cancelled", "finished_at": utc_now()}, synchronize_session=False)
    db.commit()
    db.refresh(row)
    return _schedule(row)


@router.delete("/{connection_id}/schedules/{schedule_id}", status_code=204)
def delete_schedule(connection_id: int, schedule_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    if not db.query(ScheduledQuery).filter_by(id=schedule_id, user_id=user.id, connection_id=connection_id).delete():
        raise HTTPException(404, "Schedule not found")
    db.query(QueryJob).filter_by(schedule_id=schedule_id, user_id=user.id, status="queued").update(
        {"status": "cancelled", "finished_at": utc_now()}, synchronize_session=False)
    db.commit()
