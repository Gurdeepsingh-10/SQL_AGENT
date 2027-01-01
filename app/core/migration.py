"""Produce a review-only schema migration draft; never performs target writes."""
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError
from app.core.sql_guard import _DIALECTS


def draft_schema(tables, source, target):
    statements = []
    for table in tables:
        warnings = []
        try:
            if len(table["columns"]) > 100:
                raise ValueError("Table has too many columns.")
            columns = []
            primary = []
            for column in table["columns"]:
                data_type = exp.DataType.build(column["type"], dialect=_DIALECTS[source])
                if data_type.this == exp.DataType.Type.USERDEFINED:
                    raise ValueError("User-defined type requires manual mapping.")
                identifier = exp.to_identifier(column["name"], quoted=True)
                constraints = []
                if not column["nullable"]:
                    constraints.append(exp.ColumnConstraint(kind=exp.NotNullColumnConstraint()))
                columns.append(exp.ColumnDef(this=identifier, kind=data_type, constraints=constraints))
                if column["primary_key"]:
                    primary.append(identifier.copy())
            if primary:
                columns.append(exp.PrimaryKey(expressions=primary))
            statement = exp.Create(this=exp.Schema(this=exp.Table(this=exp.to_identifier(table["name"], quoted=True)),
                                                   expressions=columns), kind="TABLE")
            sql = statement.sql(dialect=_DIALECTS[target], unsupported_level=ErrorLevel.RAISE, pretty=True)
            if table["foreign_keys"]:
                warnings.append("Foreign keys are listed separately; add them after creating and validating target tables.")
            statements.append({"table": table["name"], "sql": sql + ";", "foreign_keys": table["foreign_keys"],
                               "warnings": warnings})
        except (ValueError, SqlglotError):
            statements.append({"table": table["name"], "sql": None, "foreign_keys": table["foreign_keys"],
                               "warnings": ["One or more column types need manual migration."]})
    return {"source": source, "target": target, "tables": statements,
            "review": ["Draft only: no target database was contacted and no data has been copied.",
                       "Review type precision, identity/default values, generated columns, indexes, triggers, checks, unique constraints, views and permissions.",
                       "Create tables on a disposable target, load data separately, validate row counts and referential integrity, then add foreign keys.",
                       "Back up both databases and obtain operator approval before applying any production migration."]}
