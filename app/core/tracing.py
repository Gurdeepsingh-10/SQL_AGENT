"""Opt-in telemetry: bounded operation names, no prompt, SQL, identity or URL capture."""
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from app.config import settings

_provider = None


def start_tracing():
    global _provider
    if not settings.OTEL_EXPORTER_OTLP_ENDPOINT or _provider is not None:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    endpoint = settings.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip("/") + "/v1/traces"
    _provider = TracerProvider(resource=Resource.create({"service.name": "sql-agent"}))
    _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=3),
                                                   max_queue_size=512, export_timeout_millis=3000))


def tracer():
    return _provider.get_tracer("sql-agent.http") if _provider else trace.NoOpTracer()


def stop_tracing():
    global _provider
    if _provider:
        _provider.shutdown()
        _provider = None
