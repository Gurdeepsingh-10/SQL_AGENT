"""
Read-only execution boundary for SQLite and PostgreSQL.
Enforces the AST policy, database read-only controls, row caps and statement deadlines.
"""

from sqlalchemy import text
from sqlalchemy.engine import Engine
from typing import Dict, Any, List, Optional
import time
from threading import Timer
import json
import base64
from app.utils.logger import get_logger
from app.config import settings
from app.core.sql_guard import inject_row_limit, MAX_RESULT_ROWS
from app.core.metrics import SQL_EXECUTIONS
from sqlglot.errors import SqlglotError

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Error classification
# ---------------------------------------------------------------------------

# Transient errors that warrant a retry
_TRANSIENT_ERROR_PATTERNS = [
    "deadlock",
    "lock timeout",
    "connection reset",
    "connection refused",
    "too many connections",
    "server closed the connection",
    "operational error",
    "timeout",
    "temporarily unavailable",
    "the database system is starting up",
    "recovery in progress",
    "ssl connection has been closed unexpectedly",
    "terminating connection due to idle",
]

# Permanent errors that should not be retried
_PERMANENT_ERROR_PATTERNS = [
    "syntax error",
    "no such table",
    "no such column",
    "table not found",
    "column not found",
    "permission denied",
    "access denied",
    "does not exist",
    "ambiguous column",
    "duplicate column",
    "unique constraint",
    "foreign key constraint",
    "not null constraint",
    "check constraint",
]



def _classify_error(error_message: str) -> str:
    """
    Classify a database error as 'transient', 'schema', 'permission', or 'permanent'.
    """
    msg_lower = error_message.lower()

    if any(p in msg_lower for p in _TRANSIENT_ERROR_PATTERNS):
        return "transient"

    if any(p in msg_lower for p in ["no such table", "table not found", "does not exist",
                                      "no such column", "column not found", "ambiguous column"]):
        return "schema"

    if any(p in msg_lower for p in ["permission denied", "access denied"]):
        return "permission"

    if any(p in msg_lower for p in ["unique constraint", "duplicate key", "foreign key constraint", "check constraint"]):
        return "integrity"

    return "permanent"


# ---------------------------------------------------------------------------
# SQLExecutor
# ---------------------------------------------------------------------------


def _mysql_read_transaction(connection, timeout):
    # Fail closed for versions which cannot enforce these statement budgets.
    if getattr(connection.dialect, "is_mariadb", False):
        connection.exec_driver_sql(f"SET SESSION max_statement_time = {max(0.001, float(timeout))}")
    else:
        connection.exec_driver_sql(f"SET SESSION MAX_EXECUTION_TIME = {max(1, int(timeout * 1000))}")
    connection.exec_driver_sql("START TRANSACTION READ ONLY")


class SQLExecutor:
    """
    Executes SQL queries safely with retry logic, error classification,
    and result validation.
    """

    def __init__(self, engine: Engine):
        self.engine = engine

    # ------------------------------------------------------------------
    # Primary execution with retry
    # ------------------------------------------------------------------

    def execute_query(self, sql, params=None, max_rows=MAX_RESULT_ROWS, *, timeout=None):
        outcome = self._execute_query(sql, params, max_rows, timeout=timeout)
        dialect = self.engine.dialect.name
        SQL_EXECUTIONS.labels(dialect if dialect in {"sqlite", "postgresql", "mysql", "duckdb"} else "other",
                              "success" if outcome["success"] else "failure").inc()
        return outcome

    def _execute_query(
        self,
        sql: str,
        params: Optional[Dict[str, Any]] = None,
        max_rows: int = MAX_RESULT_ROWS,
        *,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Execute a single validated, read-only SQL statement.

        Safety is checked here even when the caller bypasses the agent graph.
        Only SQLite/PostgreSQL have tested database-side read-only enforcement.
        Mutations must use a separate, explicitly authorized execution path.
        """
        start = time.monotonic()
        dialect = self.engine.dialect.name
        try:
            if dialect not in {"sqlite", "postgresql", "mysql", "duckdb"}:
                raise ValueError("Read-only enforcement is not available for this database.")
            if params:
                raise ValueError("Parameterized execution is not yet supported by this interface.")
            if not isinstance(max_rows, int) or not 1 <= max_rows <= MAX_RESULT_ROWS:
                raise ValueError("Invalid result row limit.")
            safe_sql = inject_row_limit(sql, max_rows + 1, dialect)
            timeout = settings.QUERY_TIMEOUT_SECONDS if timeout is None else timeout
            if not isinstance(timeout, (int, float)) or not 0 < timeout <= 120:
                raise ValueError("Invalid query timeout.")
        except (ValueError, SqlglotError):
            return self._failure("validation", "SQL is unsupported or blocked by the read-only policy.")

        try:
            with self.engine.connect() as connection:
                if dialect == "postgresql":
                    with connection.begin():
                        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                        milliseconds = max(1, int(timeout * 1000))
                        connection.exec_driver_sql(f"SET LOCAL statement_timeout = {milliseconds}")
                        # Server-side cursor prevents buffering an unbounded result.
                        result = connection.execution_options(stream_results=True).exec_driver_sql(safe_sql)
                        try:
                            return self._read_result(result, max_rows, start)
                        finally:
                            result.close()
                if dialect == "mysql":
                    with connection.begin():
                        _mysql_read_transaction(connection, timeout)
                        result = connection.execution_options(stream_results=True).exec_driver_sql(safe_sql)
                        try:
                            return self._read_result(result, max_rows, start)
                        finally:
                            result.close()
                if dialect == "duckdb":
                    # The target is opened read-only with external access and extension
                    # loading disabled. DuckDB interruption is cooperative.
                    raw = connection.connection.driver_connection
                    timer = Timer(timeout, raw.interrupt)
                    timer.daemon = True
                    timer.start()
                    try:
                        result = connection.exec_driver_sql(safe_sql)
                        try:
                            return self._read_result(result, max_rows, start)
                        finally:
                            result.close()
                    finally:
                        timer.cancel()
                        timer.join()
                # SQLite lacks SET TRANSACTION READ ONLY. The connection-local
                # query_only pragma is reset in finally before returning it to the pool.
                raw = connection.connection.driver_connection
                previous_mode = raw.execute("PRAGMA query_only").fetchone()[0]
                raw.execute("PRAGMA query_only = ON")
                deadline = time.monotonic() + timeout
                raw.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
                try:
                    result = connection.exec_driver_sql(safe_sql)
                    try:
                        return self._read_result(result, max_rows, start)
                    finally:
                        result.close()
                finally:
                    raw.set_progress_handler(None, 0)
                    connection.rollback()
                    raw.execute(f"PRAGMA query_only = {int(previous_mode)}")
        except Exception as exc:
            error_type = _classify_error(str(exc))
            logger.warning("Read-only execution failed (%s, %s)", error_type, type(exc).__name__)
            return self._failure(error_type, "Database query failed.", time.monotonic() - start)

    @staticmethod
    def _failure(error_type: str, message: str, elapsed: float = 0.0) -> Dict[str, Any]:
        return {"success": False, "data": None, "row_count": 0, "columns": [],
                "execution_time": elapsed, "error": message, "error_type": error_type,
                "truncated": False, "message": message}

    @staticmethod
    def _read_result(result, max_rows: int, start: float) -> Dict[str, Any]:
        if not result.returns_rows:
            raise ValueError("Expected a read-only row-returning query.")
        # Ensure repeated projection names do not overwrite one another.
        columns = []
        for key in result.keys():
            name = str(key)
            unique = name
            suffix = 2
            while unique in columns:
                unique = f"{name}_{suffix}"
                suffix += 1
            columns.append(unique)
        data = []
        total_bytes = 0
        truncated = False
        for row in result:
            if len(data) >= max_rows:
                truncated = True
                break
            normalized = []
            for value in row:
                if isinstance(value, bytes):
                    value = "base64:" + base64.b64encode(value[:24000]).decode()
                elif value is not None and not isinstance(value, (str, int, float, bool)):
                    value = str(value)
                if isinstance(value, str) and len(value) > 32768:
                    value = value[:32768] + "…"
                    truncated = True
                if isinstance(value, float) and not (-float("inf") < value < float("inf")):
                    value = str(value)
                normalized.append(value)
            record = dict(zip(columns, normalized))
            total_bytes += len(json.dumps(record, ensure_ascii=False).encode("utf-8"))
            if total_bytes > 2 * 1024 * 1024:
                truncated = True
                break
            data.append(record)
        return {"success": True, "data": data, "row_count": len(data), "columns": columns,
                "execution_time": time.monotonic() - start, "truncated": truncated,
                "error": None, "error_type": None,
                "message": f"Query returned {len(data)} row(s)" + (" (result capped)" if truncated else "")}

    def execute_with_timeout(self, sql: str, params=None, timeout=None) -> Dict[str, Any]:
        return self.execute_query(sql, params, timeout=timeout)

    def execute_batch(self, queries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Legacy API: reject batch execution until an atomic write workflow exists."""
        return [self._failure("validation", "Batch execution is disabled.")]

    def explain_query(self, sql: str) -> Dict[str, Any]:
        """Only an admitted read-only statement may be explained, never ANALYZE."""
        try:
            dialect = self.engine.dialect.name
            if dialect not in {"sqlite", "postgresql", "mysql", "duckdb"}:
                raise ValueError("Unsupported dialect.")
            safe_sql = inject_row_limit(sql, dialect=dialect)
            with self.engine.connect() as connection:
                with connection.begin():
                    if dialect == "postgresql":
                        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                        connection.exec_driver_sql("SET LOCAL statement_timeout = 5000")
                    if dialect == "mysql":
                        _mysql_read_transaction(connection, 5)
                    prefix = "EXPLAIN QUERY PLAN " if dialect == "sqlite" else "EXPLAIN "
                    timer = None
                    if dialect == "duckdb":
                        timer = Timer(5, connection.connection.driver_connection.interrupt)
                        timer.daemon = True
                        timer.start()
                    try:
                        result = connection.exec_driver_sql(prefix + safe_sql)
                        plan = [dict(zip(result.keys(), row)) for row in result.fetchmany(100)]
                        result.close()
                    finally:
                        if timer:
                            timer.cancel()
                            timer.join()
            return {"success": True, "execution_plan": plan, "message": "Execution plan retrieved"}
        except Exception:
            return {"success": False, "execution_plan": None, "error": "Unable to retrieve execution plan",
                    "message": "Unable to retrieve execution plan"}

    # ------------------------------------------------------------------
    # Connection test
    # ------------------------------------------------------------------

    def test_connection(self) -> bool:
        """Test database connectivity."""
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            logger.info("[SQLExecutor] Connection test successful")
            return True
        except Exception as e:
            logger.warning("Database connectivity test failed (%s)", type(e).__name__)
            return False

    # ------------------------------------------------------------------
    # Result formatting
    # ------------------------------------------------------------------

    def format_results_for_user(self, results: Dict[str, Any]) -> str:
        """Format query results into a clean, intelligent summary.

        The frontend renders the full table separately, so this message
        should be a concise, human-readable headline — NOT a row-by-row dump.
        """
        if not results["success"]:
            error_type = results.get("error_type", "")
            if error_type == "schema":
                return "The query referenced a table or column that doesn't exist. Please check the schema and try again."
            elif error_type == "permission":
                return "Permission denied. I am not allowed to perform this operation."
            elif error_type == "integrity":
                return "This operation would violate a database constraint (e.g., a record with this ID or name already exists)."
            elif error_type == "transient":
                return "A temporary database error occurred. Please try again."
            return "I encountered a database error while executing the query."

        # ── DML / DDL success ────────────────────────────────────────────────
        if results["data"] is None:
            if results.get("is_ddl"):
                return "✅ Done! The operation completed successfully."
            row_count = results.get("row_count", 0)
            if row_count <= 0:
                return "✅ Done! The operation completed successfully."
            elif row_count == 1:
                return "✅ 1 row affected."
            return f"✅ Affected {row_count} rows."

        # ── SELECT results ───────────────────────────────────────────────────
        row_count = results["row_count"]
        data = results["data"]
        truncated = results.get("truncated", False)

        if row_count == 0:
            return "The query ran successfully but returned no matching records."

        # Detect table name from context if possible (best-effort)
        noun = "record" if row_count == 1 else "records"

        # Truncation notice
        if truncated:
            return (
                f"✅ Showing the first {row_count:,} {noun} "
                f"(result set is larger — add a LIMIT or WHERE clause to narrow it down)."
            )

        # Single row — show it inline as a compact summary
        if row_count == 1:
            pairs = ", ".join(f"{k}: **{v}**" for k, v in data[0].items())
            return f"✅ Found 1 {noun}: {pairs}"

        # Small result (2–5 rows) — still just show the count; table renders below
        if row_count <= 5:
            return f"✅ Found {row_count} {noun}."

        # Larger result — give a meaningful headline
        return f"✅ Found {row_count:,} {noun}."
