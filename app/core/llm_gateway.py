"""Provider-neutral chat gateway with bounded failover and circuit breakers.

Only predefined provider URLs are reachable. No user-supplied URL or key is
used here. The API requires explicit opt-in before submitting schema context.
"""
from dataclasses import dataclass
from threading import RLock
import time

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


class LLMGateway:
    def __init__(self, client_factory=None, clock=time.monotonic):
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(25, connect=5), follow_redirects=False))
        self._clock = clock
        self._lock = RLock()
        self._unavailable_until = {}
        self._cursor = 0

    @staticmethod
    def providers():
        candidates = [
            Provider("groq", "https://api.groq.com/openai/v1/chat/completions",
                     settings.GROQ_API_KEY, settings.GROQ_MODEL, settings.GROQ_FAST_MODEL),
            Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     settings.GEMINI_API_KEY, settings.GEMINI_MODEL, settings.GEMINI_FAST_MODEL),
        ]
        return [p for p in candidates if p.api_key and p.primary_model]

    def _ordered(self):
        providers = self.providers()
        with self._lock:
            providers = [p for p in providers if self._unavailable_until.get(p.name, 0) <= self._clock()]
            if settings.LLM_ROUTING_MODE == "round_robin" and providers:
                index = self._cursor % len(providers)
                self._cursor += 1
                providers = providers[index:] + providers[:index]
        return providers

    def _cooldown(self, name, seconds):
        with self._lock:
            self._unavailable_until[name] = self._clock() + seconds

    def complete(self, model: str, messages: list, temperature: float = 0.1, max_tokens: int = 800) -> str:
        if not 1 <= max_tokens <= 4000 or sum(len(str(m.get("content", ""))) for m in messages) > 100_000:
            raise LLMUnavailable("AI request exceeds its configured budget")
        fast = bool(settings.GROQ_FAST_MODEL and model == settings.GROQ_FAST_MODEL)
        for provider in self._ordered():
            selected = (provider.fast_model or provider.primary_model) if fast else provider.primary_model
            try:
                with self._client_factory() as client:
                    response = client.post(provider.url, headers={"Authorization": f"Bearer {provider.api_key}"},
                        json={"model": selected, "messages": messages, "temperature": temperature,
                              "max_tokens": max_tokens})
                status = response.status_code
                if status >= 400:
                    # Rate limits, upstream outages and invalid server credentials
                    # isolate the affected provider instead of retrying it blindly.
                    if status == 429:
                        try:
                            cooldown = min(120, max(5, float(response.headers.get("Retry-After", "30"))))
                        except ValueError:
                            cooldown = 30
                    else:
                        cooldown = 20 if status >= 500 or status == 408 else 60
                    AI_PROVIDER_REQUESTS.labels(provider.name, "rate_limited" if status == 429 else "failure").inc()
                    self._cooldown(provider.name, cooldown)
                    logger.warning("LLM provider %s rejected request (status=%s)", provider.name, status)
                    continue
                content = response.json()["choices"][0]["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    self._cooldown(provider.name, 10)
                    continue
                AI_PROVIDER_REQUESTS.labels(provider.name, "success").inc()
                return content.strip()
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                AI_PROVIDER_REQUESTS.labels(provider.name, "failure").inc()
                self._cooldown(provider.name, 20)
                logger.warning("LLM provider %s unavailable", provider.name)
        raise LLMUnavailable("No configured AI provider is currently available")


gateway = LLMGateway()
