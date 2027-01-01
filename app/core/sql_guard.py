"""Dialect-aware, fail-closed SQL admission policy.

Parsing is not a substitute for least-privilege database credentials. The
executor must independently enforce the policy and database read-only mode.
Only a single, supported statement is admitted; unknown syntax is rejected.
"""
from typing import Literal, Optional

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel

RiskLevel = Literal["SAFE", "CONFIRM", "DANGER", "BLOCKED"]
MAX_RESULT_ROWS = 500
MAX_SQL_LENGTH = 50_000
_DIALECTS = {"postgresql": "postgres", "postgres": "postgres", "sqlite": "sqlite",
             "mysql": "mysql", "mariadb": "mysql", "duckdb": "duckdb"}
_QUERY_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)
_DML = frozenset({"Insert", "Update", "Delete", "Merge"})
_DDL = frozenset({"Create", "Drop", "Alter", "AlterTable", "TruncateTable", "Truncate"})
_BLOCKED_NODES = frozenset({
    "Command", "Into", "Lock", "Grant", "Revoke", "Copy", "Execute", "ExecuteSql",
    "Transaction", "Commit", "Rollback", "Set", "Use", "Attach", "Detach",
    "Pragma", "LoadData", "Install", "Export", "Import", "Kill", "Hint",
    "Fetch", "Parameter", "SessionParameter", "PropertyEQ",
})
# Unknown/UDF functions can have arbitrary side effects, even inside SELECT.
# Only common analytical built-ins are admitted when SQLGlot cannot type them.
_ANONYMOUS_ALLOW = frozenset({
    "ROUND", "COALESCE", "NULLIF", "ABS", "LOWER", "UPPER", "TRIM", "LENGTH",
    "CHAR_LENGTH", "SUBSTR", "SUBSTRING", "REPLACE", "CONCAT", "CONCAT_WS",
    "DATE", "DATETIME", "TIME", "STRFTIME", "JULIANDAY", "UNIXEPOCH",
    "DATE_TRUNC", "DATE_PART", "TO_CHAR", "TO_DATE", "TO_TIMESTAMP",
    "GREATEST", "LEAST", "CEIL", "FLOOR", "POWER", "SQRT", "MOD",
    "GROUP_CONCAT", "STRING_AGG", "ARRAY_AGG", "JSON_AGG", "JSONB_AGG",
    "JSON_EXTRACT", "JSON_EXTRACT_PATH", "JSON_EXTRACT_PATH_TEXT",
    "IFNULL", "IF", "IIF", "TOTAL", "GENERATE_SERIES",
})
_UNSAFE_FUNCTIONS = frozenset({
    "PG_SLEEP", "PG_READ_FILE", "PG_READ_BINARY_FILE", "PG_LS_DIR", "PG_STAT_FILE",
    "PG_LOGICAL_EMIT_MESSAGE", "PG_NOTIFY", "SET_CONFIG", "NEXTVAL", "SETVAL",
    "LOAD_FILE", "LOAD_EXTENSION", "READFILE", "WRITEFILE", "SLEEP",
    "BENCHMARK", "DBLINK", "HTTP_GET", "HTTP_POST", "READ_CSV", "READ_PARQUET",
    "READ_JSON", "READ_BLOB", "CURRENT_SETTING",
})


def _parse_one(sql: str, dialect: str) -> exp.Expression:
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("Empty SQL statement.")
    if len(sql) > MAX_SQL_LENGTH:
        raise ValueError("SQL statement exceeds the length limit.")
    if dialect not in _DIALECTS:
        raise ValueError("Unsupported database dialect.")
    try:
        statements = [s for s in sqlglot.parse(sql, read=_DIALECTS[dialect],
                                              error_level=ErrorLevel.RAISE) if s is not None]
    except Exception:
        raise ValueError("SQL could not be safely parsed.") from None
    if len(statements) != 1:
        raise ValueError("Exactly one SQL statement is required.")
    return statements[0]


def _risk(statement: exp.Expression) -> tuple[RiskLevel, Optional[str]]:
    kind = type(statement).__name__
    for node in statement.walk():
        node_type = type(node).__name__
        if node_type in _BLOCKED_NODES:
            return "BLOCKED", "Administrative, locking, or unsupported SQL is not allowed."
        if node is not statement and node_type in (_DML | _DDL):
            return "BLOCKED", "Nested data or schema modifications are not allowed."
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Func):
            return "BLOCKED", "Schema-qualified functions are not allowed."
        if isinstance(node, exp.Table) and not isinstance(node.this, exp.Identifier):
            return "BLOCKED", "Table-valued functions and external data sources are not allowed."
        if isinstance(node, exp.Func):
            function_name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).upper()
            if function_name in _UNSAFE_FUNCTIONS:
                return "BLOCKED", "This SQL function is not allowed."
            if isinstance(node, exp.Anonymous) and function_name not in _ANONYMOUS_ALLOW:
                return "BLOCKED", "Unrecognized SQL function; execution is disabled."
    if isinstance(statement, _QUERY_TYPES):
        return "SAFE", None
    if kind in _DML:
        return "CONFIRM", "This statement modifies data and requires explicit approval."
    if kind in _DDL:
        return "DANGER", "This statement alters database structure and requires explicit approval."
    return "BLOCKED", "This SQL statement type is not supported."


def classify_sql_risk(sql: str, dialect: str = "postgresql") -> tuple[RiskLevel, Optional[str]]:
    try:
        return _risk(_parse_one(sql, dialect))
    except ValueError as exc:
        return "BLOCKED", str(exc)
    except Exception:
        return "BLOCKED", "SQL safety validation failed."


def inject_row_limit(sql: str, limit: int = MAX_RESULT_ROWS, dialect: str = "postgresql") -> str:
    """Return canonical read-only SQL capped at the outermost query level.

    The original untrusted text is never executed when the parser rejects it.
    An existing smaller literal LIMIT is preserved; literals and nested limits
    are not modified. Unknown or non-read-only statements raise ValueError.
    """
    if not isinstance(limit, int) or not 1 <= limit <= MAX_RESULT_ROWS + 1:
        raise ValueError("Invalid result row limit.")
    statement = _parse_one(sql, dialect)
    risk, message = _risk(statement)
    if risk != "SAFE":
        raise ValueError(message or "Only read-only SQL is enabled.")
    existing_limit = statement.args.get("limit")
    if existing_limit is not None:
        value = existing_limit.expression
        if not isinstance(value, exp.Literal) or not value.is_int or int(value.this) < 0:
            raise ValueError("LIMIT must be a non-negative integer literal.")
        limit = min(int(value.this), limit)
    statement = statement.limit(limit)
    return statement.sql(dialect=_DIALECTS[dialect], unsupported_level=ErrorLevel.RAISE)
