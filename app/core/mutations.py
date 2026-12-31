"""Explicit opt-in, separate write connection and bounded transaction policy."""
import time
import re
import sqlglot
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlglot import exp
from sqlglot.errors import ErrorLevel
from app.config import settings
from app.core.connection_manager import target_options, TargetPolicyError
from app.core.sql_guard import _parse_one, _risk, _DIALECTS, MAX_SQL_LENGTH

MAX_AFFECTED_ROWS = 1000


def write_target(read_url, write_url):
    if not settings.ENABLE_SQL_MUTATIONS:
        raise TargetPolicyError("SQL writes are disabled by the operator.")
    read, write = make_url(read_url), make_url(write_url)
    validated, args = target_options(write_url)
    if read.get_backend_name() != write.get_backend_name():
        raise TargetPolicyError("Write target must match the read database.")
    if write.get_backend_name() == "sqlite":
        path = Path(write.database).resolve()
        if (not settings.WRITE_SQLITE_DIRECTORY or not path.is_relative_to(Path(settings.WRITE_SQLITE_DIRECTORY).resolve())
                or path != Path(read.database).resolve()):
            raise TargetPolicyError("SQLite writes are limited to an explicitly configured directory and matching file.")
        validated = validated.set(query={"mode": "rw", "uri": "true"})
    elif write.get_backend_name() == "postgresql":
        if (read.host, read.port or 5432, read.database) != (write.host, write.port or 5432, write.database):
            raise TargetPolicyError("Write credentials must identify the same database.")
        internal = make_url(settings.DATABASE_URL)
        if internal.get_backend_name() == "postgresql" and write.database == internal.database:
            raise TargetPolicyError("The application's internal database name cannot be used for writes.")
        if read.username == write.username:
            raise TargetPolicyError("Use a separate, least-privilege database write role.")
        args["options"] = f"-c statement_timeout={settings.QUERY_TIMEOUT_SECONDS * 1000} -c default_transaction_read_only=off"
    else:
        raise TargetPolicyError("Writes are not supported for this dialect.")
    return validated, args


def validate_mutation(sql, dialect, admin):
    stmt = _parse_one(sql, dialect)
    risk, message = _risk(stmt)
    kind = type(stmt).__name__
    if risk not in {"CONFIRM", "DANGER"}:
        raise ValueError(message or "Expected a mutation")
    if kind not in {"Insert", "Update", "Delete", "Create", "Drop", "Alter", "TruncateTable"}:
        raise ValueError("This mutation is not supported.")
    if any(t.db.lower() in {"pg_catalog", "information_schema", "sqlite_master", "sqlite_schema"}
           or t.name.lower().startswith("sqlite_") for t in stmt.find_all(exp.Table)):
        raise ValueError("System objects cannot be modified.")
    if risk == "DANGER" or kind == "Delete":
        if not admin:
            raise PermissionError("Administrator role is required for destructive or schema changes.")
    if kind in {"Update", "Delete"} and not stmt.args.get("where") and not admin:
        raise PermissionError("Unfiltered changes require an administrator.")
    if stmt.args.get("returning") or stmt.args.get("overwrite") or stmt.args.get("cascade"):
        raise ValueError("RETURNING, overwrite and cascading DDL are not permitted.")
    if kind == "Create":
        if (stmt.args.get("kind") not in {"TABLE", "INDEX"} or stmt.args.get("expression")
                or stmt.args.get("properties") or stmt.args.get("replace") or stmt.args.get("concurrently")):
            raise ValueError("Only ordinary CREATE TABLE and CREATE INDEX are supported.")
    elif kind == "Drop" and (stmt.args.get("kind") not in {"TABLE", "INDEX"} or stmt.args.get("concurrently")):
        raise ValueError("Only ordinary DROP TABLE and DROP INDEX are supported.")
    elif kind == "Alter":
        actions = stmt.args.get("actions") or []
        if stmt.args.get("kind") != "TABLE" or not actions or any(type(a).__name__ not in {"ColumnDef", "RenameColumn", "AlterRename", "AddConstraint"} for a in actions):
            raise ValueError("Only add column/constraint and rename operations are supported.")
    elif kind == "TruncateTable":
        if dialect != "postgresql" or stmt.args.get("identity") or stmt.args.get("option"):
            raise ValueError("Only ordinary PostgreSQL TRUNCATE is supported.")
    canonical = stmt.sql(dialect=_DIALECTS[dialect], unsupported_level=ErrorLevel.RAISE, comments=False)
    return canonical, risk, kind


def _transaction_statements(sql, dialect):
    if dialect not in {"sqlite", "postgresql"} or len(sql) > MAX_SQL_LENGTH:
        raise ValueError("Unsupported transaction dialect or length")
    if not re.match(r"^\s*BEGIN\s*;", sql, re.I) or not re.search(r";\s*COMMIT\s*;?\s*$", sql, re.I):
        raise ValueError("Only an explicit BEGIN; ...; COMMIT; plan is supported")
    statements = [s for s in sqlglot.parse(sql, read=_DIALECTS[dialect], error_level=ErrorLevel.RAISE) if s is not None]
    if not (3 <= len(statements) <= 7 and isinstance(statements[0], exp.Transaction)
            and isinstance(statements[-1], exp.Commit)):
        raise ValueError("A transaction must contain one to five changes")
    return statements[1:-1]


def validate_mutation_plan(sql, dialect, admin):
    """Allow ordinary single writes OR a short explicit atomic write plan."""
    if not re.match(r"^\s*BEGIN\s*;", sql, re.I):
        return validate_mutation(sql, dialect, admin)
    plans = []
    for stmt in _transaction_statements(sql, dialect):
        # Re-run the same policy on every constituent statement. No SELECT,
        # arbitrary transaction control, DCL, nested mutations or session state.
        if not isinstance(stmt, (exp.Insert, exp.Update, exp.Delete)):
            raise ValueError("Transaction plans currently support data changes only")
        plans.append(validate_mutation(stmt.sql(dialect=_DIALECTS[dialect], unsupported_level=ErrorLevel.RAISE, comments=False), dialect, admin))
    canonical = "BEGIN;\n" + ";\n".join(p[0] for p in plans) + ";\nCOMMIT;"
    return canonical, "DANGER" if any(p[1] == "DANGER" for p in plans) else "CONFIRM", "Transaction"


def execute_mutation(url, args, sql, kind):
    engine = create_engine(url, connect_args=args, poolclass=NullPool, hide_parameters=True)
    try:
        with engine.connect() as conn:
            raw = None
            try:
                with conn.begin():
                    if engine.dialect.name == "postgresql":
                        conn.exec_driver_sql("SET TRANSACTION READ WRITE")
                        conn.exec_driver_sql("SET LOCAL lock_timeout = 3000")
                        conn.exec_driver_sql("SET LOCAL statement_timeout = 10000")
                    else:
                        raw = conn.connection.driver_connection
                        raw.execute("PRAGMA foreign_keys = ON")
                        raw.execute("PRAGMA busy_timeout = 3000")
                        deadline = time.monotonic() + 10
                        raw.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
                        conn.exec_driver_sql("BEGIN IMMEDIATE")
                    statements = [(sql, kind)]
                    if kind == "Transaction":
                        statements = [(stmt.sql(dialect=_DIALECTS[engine.dialect.name], comments=False), type(stmt).__name__)
                                      for stmt in _transaction_statements(sql, engine.dialect.name)]
                    affected = 0
                    for statement, statement_kind in statements:
                        result = conn.exec_driver_sql(statement)
                        count = result.rowcount
                        result.close()
                        affected += max(0, count)
                        if statement_kind in {"Insert", "Update", "Delete"} and (count < 0 or affected > MAX_AFFECTED_ROWS):
                            raise ValueError("Affected row limit exceeded; transaction rolled back.")
                return {"success": True, "affected_rows": max(0, affected), "status": "committed"}
            finally:
                if raw is not None:
                    raw.set_progress_handler(None, 0)
    finally:
        engine.dispose()
