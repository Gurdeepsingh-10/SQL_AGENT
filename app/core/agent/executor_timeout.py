"""Compatibility wrapper; never execute SQL outside the central safety gate."""
from app.core.agent.executor import SQLExecutor


class TimeoutExecutor:
    def execute_with_timeout(self, engine, sql: str, timeout_ms: int = 1000) -> dict:
        return SQLExecutor(engine).execute_with_timeout(sql, timeout=timeout_ms / 1000)
