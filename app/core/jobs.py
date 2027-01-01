"""Durable scheduler and queue with atomic claims across metadata DB replicas."""
from datetime import timedelta
from app.config import settings
from app.core.sessions import utc_now
from app.core.connection_manager import connection_manager
from app.core.agent.executor import SQLExecutor
from app.models.jobs import ScheduledQuery, QueryJob
from app.models.user import User
from app.models.user_connection import UserConnection


def enqueue(db, user_id, connection_id, sql, schedule_id=None, max_rows=500):
    # Keep only bounded pending work per user. No result rows are retained.
    if db.query(QueryJob).filter_by(user_id=user_id).filter(QueryJob.status.in_(["queued", "running"])).count() >= 10:
        return None
    job = QueryJob(user_id=user_id, connection_id=connection_id, sql=sql,
                   schedule_id=schedule_id, max_rows=max_rows, status="queued", created_at=utc_now())
    db.add(job)
    db.flush()
    return job


def schedule_due(db, now=None):
    now = now or utc_now()
    rows = db.query(ScheduledQuery).filter(ScheduledQuery.enabled.is_(True), ScheduledQuery.next_run <= now).order_by(
        ScheduledQuery.next_run).limit(50).all()
    count = 0
    for row in rows:
        next_run = now + timedelta(minutes=row.interval_minutes)
        claimed = db.query(ScheduledQuery).filter_by(id=row.id, enabled=True, next_run=row.next_run).update(
            {"next_run": next_run}, synchronize_session=False)
        if claimed == 1:
            if not db.query(QueryJob).filter_by(schedule_id=row.id).filter(QueryJob.status.in_(["queued", "running"])).first():
                job = enqueue(db, row.user_id, row.connection_id, row.sql, row.id, row.max_rows)
                count += int(job is not None)
    db.commit()
    return count


def run_one(db):
    if not settings.ENABLE_BACKGROUND_JOBS:
        return False
    now = utc_now()
    # A crashed worker never causes automatic duplicate execution.
    db.query(QueryJob).filter(QueryJob.status == "running", QueryJob.started_at < now - timedelta(minutes=5)).update(
        {"status": "unknown", "finished_at": now, "message": "Worker lease expired; inspect before resubmitting."}, synchronize_session=False)
    db.query(QueryJob).filter(QueryJob.created_at < now - timedelta(days=30), QueryJob.status.in_(["succeeded", "failed", "unknown", "cancelled"])).delete(synchronize_session=False)
    db.commit()
    row = db.query(QueryJob).filter_by(status="queued").order_by(QueryJob.id).first()
    if not row:
        return False
    claimed = db.query(QueryJob).filter_by(id=row.id, status="queued").update(
        {"status": "running", "started_at": now}, synchronize_session=False)
    if claimed != 1:
        db.rollback()
        return False
    job_id = row.id
    db.commit()
    row = db.get(QueryJob, job_id)
    success, row_count, elapsed, message = False, 0, 0, "Connection or account is unavailable."
    if row:
        user = db.get(User, row.user_id)
        target = db.query(UserConnection).filter_by(id=row.connection_id, user_id=row.user_id, is_active=True).first()
        if user and user.is_active and target:
            try:
                engine = connection_manager.get_engine(target.id, connection_manager.decrypt_connection_url(target.connection_url))
                result = SQLExecutor(engine).execute_query(row.sql, max_rows=row.max_rows, timeout=15)
                success, row_count, elapsed = result["success"], result["row_count"], result["execution_time"]
                message = "Read-only query completed" if success else "Read-only query failed"
                if result["truncated"]:
                    message += " (result capped)"
            except Exception:
                message = "Database job failed"
        db.query(QueryJob).filter_by(id=job_id, status="running").update(
            {"status": "succeeded" if success else "failed", "finished_at": utc_now(),
             "row_count": row_count, "elapsed": elapsed, "message": message}, synchronize_session=False)
        db.commit()
    return True
