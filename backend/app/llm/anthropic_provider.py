"""Claude via the official Anthropic SDK, with structured JSON output.

SDK retries are disabled (max_retries=0) because the evaluation pipeline runs its own retry
policy, so every attempt, wait and error is visible in the evaluation trace.
"""
import time
from functools import lru_cache

import anthropic

from app.config import get_settings
from app.llm.base import LLMError, LLMRequest, LLMResult


@lru_cache
def _client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, max_retries=0)


def _retry_after(err: anthropic.APIStatusError) -> float | None:
    try:
        return float(err.response.headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        return None


class AnthropicProvider:
    name = "anthropic"

    def complete(self, req: LLMRequest, timeout: float) -> LLMResult:
        key = get_settings().anthropic_api_key
        if not key:
            raise LLMError("not_configured", "ANTHROPIC_API_KEY is not set; use a mock model or add a key", False)
        output_config: dict = {"format": {"type": "json_schema", "schema": req.schema}}
        if req.effort:
            output_config["effort"] = req.effort
        started = time.perf_counter()
        try:
            resp = _client(key).with_options(timeout=timeout).messages.create(
                model=req.model,
                max_tokens=req.max_tokens,
                system=req.system,
                messages=req.messages,
                output_config=output_config,
            )
        # most specific first: APITimeoutError is a subclass of APIConnectionError
        except anthropic.APITimeoutError:
            raise LLMError("timeout", f"Model call exceeded {timeout:.0f}s", True)
        except anthropic.APIConnectionError as e:
            raise LLMError("connection", f"Network error: {e}", True)
        except anthropic.RateLimitError as e:
            raise LLMError("rate_limited", "Provider rate limit hit", True, _retry_after(e))
        except anthropic.AuthenticationError:
            raise LLMError("auth", "Invalid Anthropic API key", False)
        except anthropic.BadRequestError as e:
            raise LLMError("bad_request", e.message, False)
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:  # includes 529 overloaded
                raise LLMError("provider_unavailable", f"Provider error {e.status_code}", True, _retry_after(e))
            raise LLMError("provider_error", e.message, False)

        latency = int((time.perf_counter() - started) * 1000)
        if resp.stop_reason == "refusal":
            raise LLMError("refusal", "Model declined to evaluate this conversation", False)
        if resp.stop_reason == "max_tokens":
            raise LLMError("truncated", "Output hit max_tokens before the JSON was complete", False)
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return LLMResult(text=text, model=resp.model, input_tokens=resp.usage.input_tokens,
                         output_tokens=resp.usage.output_tokens, latency_ms=latency)
