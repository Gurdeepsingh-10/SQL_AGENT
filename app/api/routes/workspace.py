"""Authenticated, connection-scoped SQL editor and explorer endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from app.core.introspection import inspect_target
from app.core.distributed import cached_schema, save_schema
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_current_user
from app.database import get_db
from app.core.connection_manager import connection_manager
from app.core.agent.executor import SQLExecutor
from app.core.sql_guard import MAX_SQL_LENGTH, MAX_RESULT_ROWS
from app.models.user import User
from app.models.user_connection import UserConnection
from app.models.workspace import WorkspaceHistory, SavedQuery, SavedQueryVersion

router = APIRouter(prefix="/workspace", tags=["SQL Workspace"])


class SQLRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)
    max_rows: int = Field(default=MAX_RESULT_ROWS, ge=1, le=MAX_RESULT_ROWS)


class SavedQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    sql: str = Field(min_length=1, max_length=MAX_SQL_LENGTH)


class SavedQueryUpdate(SavedQueryRequest):
    expected_version: int = Field(ge=1)


def _owned_connection(db, user, connection_id):
    connection = db.query(UserConnection).filter_by(
        id=connection_id, user_id=user.id, is_active=True
    ).first()
    if connection is None:
        raise HTTPException(404, "Connection not found")
    return connection


def _engine(connection):
    try:
        url = connection_manager.decrypt_connection_url(connection.connection_url)
        return connection_manager.get_engine(connection.id, url)
    except Exception:
        raise HTTPException(503, "Database connection is unavailable") from None


def _saved(db, user, connection_id, query_id):
    _owned_connection(db, user, connection_id)
    saved = db.query(SavedQuery).filter_by(id=query_id, connection_id=connection_id, user_id=user.id).first()
    if saved is None:
        raise HTTPException(404, "Saved query not found")
    return saved


def _serialize_saved(saved):
    return {"id": saved.id, "name": saved.name, "sql": saved.sql, "version": saved.version,
            "created_at": saved.created_at}


@router.post("/{connection_id}/query")
def run_query(connection_id: int, request: SQLRequest,
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    connection = _owned_connection(db, user, connection_id)
    result = SQLExecutor(_engine(connection)).execute_query(request.sql, max_rows=request.max_rows)
    db.add(WorkspaceHistory(user_id=user.id, connection_id=connection.id, sql=request.sql,
                            success=result["success"], row_count=result["row_count"],
                            elapsed=result["execution_time"]))
    db.commit()
    if result["success"]:
        from app.core.analytics import suggest_chart
        result["chart"] = suggest_chart(result)
    return result


@router.post("/{connection_id}/explain")
def explain_query(connection_id: int, request: SQLRequest,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return SQLExecutor(_engine(_owned_connection(db, user, connection_id))).explain_query(request.sql)


@router.get("/{connection_id}/schema")
def schema(connection_id: int, page: int = Query(1, ge=1, le=10000),
           limit: int = Query(100, ge=1, le=100), q: str = Query("", max_length=120),
           user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List table and relationship metadata without selecting table data."""
    owned = _owned_connection(db, user, connection_id)
    return connection_schema(owned, user.id, page, limit, q)


def connection_schema(owned, user_id, page=1, limit=100, q="", requested_names=None):
    connection_id = owned.id
    cacheable = page == 1 and limit == 100 and not q.strip() and requested_names is None
    existing = cached_schema(user_id, connection_id, owned.connection_url) if cacheable else None
    if existing is not None and "page" in existing:
        return existing
    engine = _engine(owned)
    try:
        with engine.connect() as connection:
            inspector = inspect_target(connection)
            names = sorted(inspector.get_table_names())
            tables = []
            # PostgreSQL implements bulk catalog reflection. Other dialects
            # may internally fall back to individual lookups.
            total = len(names)
            if requested_names is not None:
                names = [name for name in names if name in requested_names]
            if q.strip():
                names = [name for name in names if q.strip().casefold() in name.casefold()]
            selected = names[(page-1)*limit:page*limit]
            bulk = None
            if selected and engine.dialect.name == "postgresql":
                try:
                    bulk = tuple({key[1]: value for key, value in method(filter_names=selected).items()}
                                 for method in (inspector.get_multi_columns, inspector.get_multi_pk_constraint,
                                                inspector.get_multi_foreign_keys))
                except NotImplementedError:
                    bulk = None
            for name in selected:
                columns = bulk[0].get(name, []) if bulk is not None else inspector.get_columns(name)
                pk = (bulk[1].get(name, {}) if bulk is not None else inspector.get_pk_constraint(name)).get("constrained_columns") or []
                fks = bulk[2].get(name, []) if bulk is not None else inspector.get_foreign_keys(name)
                tables.append({
                    "name": name,
                    "columns": [{"name": column["name"], "type": str(column["type"]),
                                 "nullable": column["nullable"], "primary_key": column["name"] in pk}
                                for column in columns],
                    "foreign_keys": [{"columns": fk["constrained_columns"],
                                      "referred_table": fk["referred_table"],
                                      "referred_columns": fk["referred_columns"]} for fk in fks],
                })
            payload = {"dialect": engine.dialect.name, "tables": tables,
                       "total_tables": total, "matching_tables": len(names), "page": page, "page_size": limit,
                       "has_next": page*limit < len(names), "truncated": page*limit < len(names) or page > 1}
            if cacheable:
                save_schema(user_id, connection_id, owned.connection_url, payload)
            return payload
    except Exception:
        raise HTTPException(503, "Database schema is unavailable") from None


@router.get("/{connection_id}/history")
def history(connection_id: int, limit: int = Query(50, ge=1, le=100),
            user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    rows = db.query(WorkspaceHistory).filter_by(user_id=user.id, connection_id=connection_id).order_by(
        WorkspaceHistory.id.desc()).limit(limit).all()
    return [{"id": r.id, "sql": r.sql, "success": r.success, "row_count": r.row_count,
             "elapsed": r.elapsed, "created_at": r.created_at} for r in rows]


@router.delete("/{connection_id}/history", status_code=204)
def clear_history(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    db.query(WorkspaceHistory).filter_by(user_id=user.id, connection_id=connection_id).delete()
    db.commit()


@router.get("/{connection_id}/saved")
def list_saved(connection_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    rows = db.query(SavedQuery).filter_by(user_id=user.id, connection_id=connection_id).order_by(
        SavedQuery.id.desc()).limit(100).all()
    return [_serialize_saved(row) for row in rows]


@router.post("/{connection_id}/saved", status_code=201)
def save_query(connection_id: int, request: SavedQueryRequest,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned_connection(db, user, connection_id)
    if db.query(SavedQuery).filter_by(user_id=user.id, connection_id=connection_id).count() >= 100:
        raise HTTPException(409, "Saved query limit reached")
    saved = SavedQuery(user_id=user.id, connection_id=connection_id, name=request.name.strip(), sql=request.sql)
    if not saved.name:
        raise HTTPException(422, "Query name cannot be blank")
    db.add(saved)
    db.flush()
    db.add(SavedQueryVersion(query_id=saved.id, version=1, name=saved.name, sql=saved.sql))
    db.commit()
    db.refresh(saved)
    return _serialize_saved(saved)


@router.put("/{connection_id}/saved/{query_id}")
def update_saved(connection_id: int, query_id: int, request: SavedQueryUpdate,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    saved = _saved(db, user, connection_id, query_id)
    name = request.name.strip()
    if not name:
        raise HTTPException(422, "Query name cannot be blank")
    if request.expected_version >= 100:
        raise HTTPException(409, "Version limit reached")
    version = request.expected_version + 1
    count = db.query(SavedQuery).filter_by(id=saved.id, user_id=user.id,
                                           version=request.expected_version).update(
        {"name": name, "sql": request.sql, "version": version}, synchronize_session=False)
    if count != 1:
        db.rollback()
        raise HTTPException(409, "Saved query changed; refresh and retry")
    db.add(SavedQueryVersion(query_id=saved.id, name=name, sql=request.sql, version=version))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Saved query changed; refresh and retry") from None
    db.refresh(saved)
    return _serialize_saved(saved)


@router.get("/{connection_id}/saved/{query_id}/versions")
def versions(connection_id: int, query_id: int,
             user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    saved = _saved(db, user, connection_id, query_id)
    rows = db.query(SavedQueryVersion).filter_by(query_id=saved.id).order_by(SavedQueryVersion.version.desc()).all()
    return [{"version": r.version, "name": r.name, "sql": r.sql, "created_at": r.created_at} for r in rows]


@router.delete("/{connection_id}/saved/{query_id}", status_code=204)
def delete_saved(connection_id: int, query_id: int,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    saved = _saved(db, user, connection_id, query_id)
    db.query(SavedQueryVersion).filter_by(query_id=saved.id).delete()
    db.delete(saved)
    db.commit()
