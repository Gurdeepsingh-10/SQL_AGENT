"""Provider-neutral chat gateway with bounded failover and circuit breakers.

Only predefined provider URLs are reachable. No user-supplied URL or key is
used here. The API requires explicit opt-in before submitting schema context.
"""
from dataclasses import dataclass
from contextvars import ContextVar
from contextlib import contextmanager
from hashlib import sha256
from cachetools import TTLCache
from threading import RLock
import time
import json

import httpx
from app.config import settings
from app.core.metrics import AI_PROVIDER_REQUESTS
from app.utils.logger import get_logger

logger = get_logger(__name__)


class LLMUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    name: str
    url: str
    api_key: str
    primary_model: str
    fast_model: str

    @property
    def circuit_key(self):
        return (self.name, sha256(self.api_key.encode()).hexdigest())


provider_context = ContextVar("llm_providers", default=None)


@contextmanager
def provider_scope(providers):
    token = provider_context.set(providers)
    try:
        yield
    finally:
        provider_context.reset(token)


class LLMGateway:
    def __init__(self, client_factory=None, clock=time.monotonic):
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(25, connect=5), follow_redirects=False, trust_env=False))
        self._clock = clock
        self._lock = RLock()
        self._unavailable_until = TTLCache(maxsize=4096, ttl=180)
        self._cursor = 0

    @staticmethod
    def providers():
        selected = provider_context.get()
        if selected is not None:
            return selected
        candidates = [
            Provider("groq", "https://api.groq.com/openai/v1/chat/completions",
                     settings.GROQ_API_KEY, settings.GROQ_MODEL, settings.GROQ_FAST_MODEL),
            Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     settings.GEMINI_API_KEY, settings.GEMINI_MODEL, settings.GEMINI_FAST_MODEL),
            Provider("openai", "https://api.openai.com/v1/chat/completions",
                     settings.OPENAI_API_KEY, settings.OPENAI_MODEL, settings.OPENAI_FAST_MODEL),
        ]
        return [p for p in candidates if p.api_key and p.primary_model]

    def _ordered(self):
        providers = self.providers()
        with self._lock:
            providers = [p for p in providers if self._unavailable_until.get(p.circuit_key, 0) <= self._clock()]
            if settings.LLM_ROUTING_MODE == "round_robin" and providers:
                index = self._cursor % len(providers)
                self._cursor += 1
                providers = providers[index:] + providers[:index]
        return providers

    def _cooldown(self, key, seconds):
        with self._lock:
            self._unavailable_until[key] = self._clock() + seconds

    def complete(self, model: str, messages: list, temperature: float = 0.1, max_tokens: int = 800) -> str:
        if not 1 <= max_tokens <= 4000 or sum(len(str(m.get("content", ""))) for m in messages) > 100_000:
            raise LLMUnavailable("AI request exceeds its configured budget")
        fast = bool(settings.GROQ_FAST_MODEL and model == settings.GROQ_FAST_MODEL)
        for provider in self._ordered():
            selected = (provider.fast_model or provider.primary_model) if fast else provider.primary_model
            try:
                with self._client_factory() as client:
                    with client.stream("POST", provider.url, headers={"Authorization": f"Bearer {provider.api_key}"} if provider.api_key else {},
                        json={"model": selected, "messages": messages, "temperature": temperature,
                              "max_tokens": max_tokens}) as response:
                        status = response.status_code
                        headers = response.headers
                        body = bytearray()
                        if 200 <= status < 300:
                            deadline = self._clock() + 25
                            for chunk in response.iter_bytes():
                                if len(body) + len(chunk) > 512_000 or self._clock() > deadline:
                                    raise ValueError("AI response exceeds budget")
                                body.extend(chunk)
                if status < 200 or status >= 300:
                    # Rate limits, upstream outages and invalid server credentials
                    # isolate the affected provider instead of retrying it blindly.
                    if status == 429:
                        try:
                            cooldown = min(120, max(5, float(headers.get("Retry-After", "30"))))
                        except ValueError:
                            cooldown = 30
                    else:
                        cooldown = 20 if status >= 500 or status == 408 else 60
                    AI_PROVIDER_REQUESTS.labels(provider.name, "rate_limited" if status == 429 else "failure").inc()
                    self._cooldown(provider.circuit_key, cooldown)
                    logger.warning("LLM provider %s rejected request (status=%s)", provider.name, status)
                    continue
                content = json.loads(body)["choices"][0]["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    self._cooldown(provider.circuit_key, 10)
                    continue
                AI_PROVIDER_REQUESTS.labels(provider.name, "success").inc()
                return content.strip()
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                AI_PROVIDER_REQUESTS.labels(provider.name, "failure").inc()
                self._cooldown(provider.circuit_key, 20)
                logger.warning("LLM provider %s unavailable", provider.name)
        raise LLMUnavailable("No configured AI provider is currently available")


gateway = LLMGateway()
