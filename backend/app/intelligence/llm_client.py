"""Provider-independent LLM service supporting Gemini (primary) and Groq."""

import asyncio
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import ConfigurationError, IntelligenceExtractionError
from backend.app.core.logging import get_logger
from backend.app.crawler.resilience import compute_backoff_seconds
from backend.app.schemas.common import TokenUsage

logger = get_logger(__name__)

# Configurable model-specific pricing (USD per 1M input / output tokens).
# Sources:
# - Google Gemini API Pricing (https://ai.google.dev/gemini-api/docs/pricing, checked 2026-12-28)
# - Groq Cloud Pricing (https://groq.com/pricing, checked 2026-12-28)
# Models not listed return None (unknown cost) rather than guessing or reporting $0.00.
PRICING_TABLE_SOURCE = (
    "Google Gemini API Pricing (https://ai.google.dev/gemini-api/docs/pricing, 2026-12-28) "
    "& Groq Pricing (https://groq.com/pricing, 2026-12-28)"
)

_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
}


def estimate_cost_usd_exact(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    """Return unrounded API cost in USD for known models, or None if pricing is unknown."""
    pricing = _MODEL_PRICING_PER_1M.get(model)
    if pricing is None:
        return None
    if prompt_tokens == 0 and completion_tokens == 0:
        return 0.0
    in_rate, out_rate = pricing
    return (prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    """Estimate API cost in USD for known models; return None if pricing is unknown."""
    exact = estimate_cost_usd_exact(model, prompt_tokens, completion_tokens)
    return round(exact, 8) if exact is not None else None


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM completion payload with provider token usage."""

    raw_text: str
    token_usage: TokenUsage
    provider: str
    model: str


class LLMClient(Protocol):
    """Protocol for provider-independent JSON-mode LLM completion clients."""

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResponse:
        """Generate a JSON string response for the given prompts."""
        ...


def _is_transient_provider_error(exc: Exception) -> bool:
    """Classify rate limits, timeouts, and 5xx provider errors as retryable."""
    msg = str(exc).lower()
    transient_markers = ("429", "rate limit", "timeout", "503", "502", "500", "temporarily")
    return any(marker in msg for marker in transient_markers)


def _gemini_compatible_schema(model_cls: type[BaseModel]) -> dict[str, object]:
    """Build a JSON schema dict without 'additionalProperties' for Gemini API compatibility."""

    def _clean(node: object) -> object:
        if isinstance(node, dict):
            return {
                k: _clean(v)
                for k, v in node.items()
                if k != "additionalProperties"
            }
        if isinstance(node, list):
            return [_clean(item) for item in node]
        return node

    cleaned = _clean(model_cls.model_json_schema())
    assert isinstance(cleaned, dict)
    return cleaned


class GeminiLLMClient:
    """Google Gemini API client using the official google-genai SDK."""

    def __init__(self, api_key: str, model: str, *, max_retries: int = 3) -> None:
        self._api_key = api_key
        self._model = model
        self._max_retries = max_retries

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResponse:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        config_kwargs: dict[str, object] = {
            "system_instruction": system_prompt,
            "response_mime_type": "application/json",
            "temperature": 0.1,
        }
        if response_schema is not None:
            config_kwargs["response_schema"] = _gemini_compatible_schema(response_schema)
        config = types.GenerateContentConfig(**config_kwargs)

        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model=self._model,
                    contents=user_prompt,
                    config=config,
                )
                raw_text = response.text or ""
                usage_meta = getattr(response, "usage_metadata", None)
                prompt_tokens = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
                completion_tokens = int(getattr(usage_meta, "candidates_token_count", 0) or 0)
                total_tokens = int(
                    getattr(usage_meta, "total_token_count", prompt_tokens + completion_tokens)
                    or (prompt_tokens + completion_tokens)
                )
                est_cost = estimate_cost_usd(self._model, prompt_tokens, completion_tokens)
                return LLMResponse(
                    raw_text=raw_text,
                    token_usage=TokenUsage(
                        provider="gemini",
                        model=self._model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        llm_requests=attempt + 1,
                        estimated_cost_usd=est_cost,
                        pricing_source=PRICING_TABLE_SOURCE if est_cost is not None else None,
                    ),
                    provider="gemini",
                    model=self._model,
                )
            except Exception as exc:
                last_exc = exc
                if not _is_transient_provider_error(exc) or attempt >= self._max_retries:
                    raise IntelligenceExtractionError(
                        f"Gemini API error: {exc}",
                        error_code="LLM_PROVIDER_ERROR",
                        retryable=_is_transient_provider_error(exc),
                    ) from exc
                delay = compute_backoff_seconds(attempt)
                logger.warning(
                    "Retrying Gemini call after transient error",
                    extra={"attempt": attempt + 1, "delay_s": delay},
                )
                await asyncio.sleep(delay)

        raise IntelligenceExtractionError(f"Gemini API error: {last_exc}", retryable=True)


class GroqLLMClient:
    """Groq API client using the official groq AsyncGroq SDK."""

    def __init__(self, api_key: str, model: str, *, max_retries: int = 3) -> None:
        self._api_key = api_key
        self._model = model
        self._max_retries = max_retries

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        response_schema: type[BaseModel] | None = None,
    ) -> LLMResponse:
        from groq import AsyncGroq

        _ = response_schema  # Groq uses json_object mode with schema in system prompt.

        client = AsyncGroq(api_key=self._api_key)
        last_exc: Exception | None = None

        for attempt in range(self._max_retries + 1):
            try:
                response = await client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.1,
                )
                raw_text = response.choices[0].message.content or ""
                usage = getattr(response, "usage", None)
                prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
                completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
                total_tokens = int(
                    getattr(usage, "total_tokens", prompt_tokens + completion_tokens)
                    or (prompt_tokens + completion_tokens)
                )
                est_cost = estimate_cost_usd(self._model, prompt_tokens, completion_tokens)
                return LLMResponse(
                    raw_text=raw_text,
                    token_usage=TokenUsage(
                        provider="groq",
                        model=self._model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        llm_requests=attempt + 1,
                        estimated_cost_usd=est_cost,
                        pricing_source=PRICING_TABLE_SOURCE if est_cost is not None else None,
                    ),
                    provider="groq",
                    model=self._model,
                )
            except Exception as exc:
                last_exc = exc
                if not _is_transient_provider_error(exc) or attempt >= self._max_retries:
                    raise IntelligenceExtractionError(
                        f"Groq API error: {exc}",
                        error_code="LLM_PROVIDER_ERROR",
                        retryable=_is_transient_provider_error(exc),
                    ) from exc
                delay = compute_backoff_seconds(attempt)
                logger.warning(
                    "Retrying Groq call after transient error",
                    extra={"attempt": attempt + 1, "delay_s": delay},
                )
                await asyncio.sleep(delay)

        raise IntelligenceExtractionError(f"Groq API error: {last_exc}", retryable=True)


def create_llm_client(settings: Settings | None = None) -> LLMClient:
    """Instantiate the configured LLM provider client or raise ConfigurationError."""
    cfg = settings or get_settings()
    if cfg.LLM_PROVIDER == "gemini":
        if not cfg.has_gemini_key or cfg.GEMINI_API_KEY is None:
            raise ConfigurationError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env to run extraction.",
                error_code="MISSING_API_CREDENTIALS",
            )
        return GeminiLLMClient(
            api_key=cfg.GEMINI_API_KEY.get_secret_value(),
            model=cfg.LLM_MODEL,
            max_retries=cfg.MAX_RETRIES,
        )

    if cfg.LLM_PROVIDER == "groq":
        if not cfg.has_groq_key or cfg.GROQ_API_KEY is None:
            raise ConfigurationError(
                "GROQ_API_KEY is not configured. Set GROQ_API_KEY in .env to run extraction.",
                error_code="MISSING_API_CREDENTIALS",
            )
        return GroqLLMClient(
            api_key=cfg.GROQ_API_KEY.get_secret_value(),
            model=cfg.LLM_MODEL,
            max_retries=cfg.MAX_RETRIES,
        )

    raise ConfigurationError(f"Unsupported LLM_PROVIDER: {cfg.LLM_PROVIDER}")
