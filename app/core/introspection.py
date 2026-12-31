"""Uniform catalog reflection with explicit DuckDB compatibility."""
from sqlalchemy import inspect
from sqlalchemy.engine import Connection


class DuckDBInspector:
    def __init__(self, bind):
        self.bind = bind

    def _fetch(self, sql, args=()):
        if isinstance(self.bind, Connection):
            return self.bind.exec_driver_sql(sql, args).fetchall()
        with self.bind.connect() as connection:
            return connection.exec_driver_sql(sql, args).fetchall()

    def get_table_names(self):
        return [row[0] for row in self._fetch(
            "SELECT table_name FROM duckdb_tables() WHERE schema_name='main' AND NOT internal AND NOT temporary ORDER BY table_name")]

    def get_columns(self, name):
        return [{"name": row[0], "type": row[1], "nullable": row[2], "default": row[3]}
                for row in self._fetch(
                    "SELECT column_name,data_type,is_nullable,column_default FROM duckdb_columns() "
                    "WHERE schema_name='main' AND NOT internal AND table_name=$1 ORDER BY column_index", (name,))]

    def get_pk_constraint(self, name):
        rows = self._fetch("SELECT constraint_column_names FROM duckdb_constraints() "
                           "WHERE schema_name='main' AND constraint_type='PRIMARY KEY' AND table_name=$1", (name,))
        return {"constrained_columns": list(rows[0][0]) if rows else []}

    def get_foreign_keys(self, name):
        return [{"constrained_columns": list(row[0]), "referred_table": row[1],
                 "referred_columns": list(row[2])} for row in self._fetch(
                     "SELECT constraint_column_names,referenced_table,referenced_column_names FROM duckdb_constraints() "
                     "WHERE schema_name='main' AND constraint_type='FOREIGN KEY' AND table_name=$1", (name,))]

    def get_indexes(self, name):
        # Expression indexes are not represented as individual column names.
        return []


def inspect_target(bind):
    return DuckDBInspector(bind) if bind.dialect.name == "duckdb" else inspect(bind)
