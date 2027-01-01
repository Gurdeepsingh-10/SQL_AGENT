"""Prometheus metrics with bounded labels and no user data."""
from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter("sql_agent_http_requests_total", "HTTP requests", ["area", "method", "status"])
HTTP_DURATION = Histogram("sql_agent_http_request_duration_seconds", "HTTP request duration", ["area", "method"])
SQL_EXECUTIONS = Counter("sql_agent_query_executions_total", "Read-only SQL execution outcomes", ["dialect", "outcome"])
AI_PROVIDER_REQUESTS = Counter("sql_agent_llm_provider_requests_total", "Provider outcomes", ["provider", "outcome"])


def request_area(path):
    area = path.strip("/").split("/", 1)[0]
    return area if area in {"auth", "agent", "connections", "workspace", "analytics", "files", "mutations", "providers", "api-keys", "teams", "rooms", "settings", "jobs", "dashboard", "health", "metrics", "static", "workspace-assets"} else "other"
