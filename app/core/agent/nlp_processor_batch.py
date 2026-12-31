"""Legacy helper uses the same bounded provider gateway as the main agent."""
import json
from app.config import settings
from app.core.llm_gateway import gateway, LLMUnavailable


class BatchNLPProcessor:
    def classify_multi_intent(self, query: str) -> list:
        try:
            result = gateway.complete(settings.GROQ_FAST_MODEL or settings.GROQ_MODEL, [
                {"role": "system", "content": "Classify independent read-only SQL subtasks. Return a JSON array."},
                {"role": "user", "content": query},
            ], temperature=0.0, max_tokens=200)
            parsed = json.loads(result)
            return parsed if isinstance(parsed, list) else []
        except (LLMUnavailable, ValueError):
            return []
