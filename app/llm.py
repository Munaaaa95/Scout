"""Shared Gemini client and helpers.

The google-genai SDK is imported lazily so the rest of the app (and the test
suite, which stubs model calls) runs even where the SDK isn't installed.
"""

import asyncio
import logging
import re
import time
from functools import lru_cache
from typing import TypeVar

import httpx2
from pydantic import BaseModel, ValidationError

from app.config import get_embedding_model, get_gemini_models

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """The model could not produce a usable result."""


class LLMRateLimited(LLMError):
    """The model provider is rate limiting us; retry later."""


# Errors worth retrying on the next model: rate limits, overload, server faults.
# Other 4xx errors (bad key, bad request) would fail the same way on every model.
_FALLBACK_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_MS = 120_000  # per Gemini request


@lru_cache
def get_client():
    from google import genai
    from google.genai import types

    # Reads GEMINI_API_KEY (or GOOGLE_API_KEY) from the environment.
    # The timeout stops a stuck request from hanging the API; a timed-out model falls back to the next.
    return genai.Client(http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))


SKIP_AFTER_TIMEOUT = 600.0  # seconds
_timed_out: dict[str, float] = {}  # model -> when it last timed out


def _models() -> list[str]:
    """Configured models in order, but ones that timed out lately go last, so each request doesn't wait for them."""
    now = time.monotonic()
    return sorted(get_gemini_models(), key=lambda m: now - _timed_out.get(m, float("-inf")) < SKIP_AFTER_TIMEOUT)


async def _extract_once(model: str, system: str, user_content: str, schema: type[T]) -> T:
    from google.genai import types

    response = await get_client().aio.models.generate_content(
        model=model,
        contents=user_content,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0,
        ),
    )
    if isinstance(response.parsed, schema):
        return response.parsed

    # parsed is empty when the output was blocked, truncated, or off-schema.
    finish = response.candidates[0].finish_reason if response.candidates else None
    block = response.prompt_feedback.block_reason if response.prompt_feedback else None
    try:
        return schema.model_validate_json(response.text or "")
    except ValidationError as exc:
        reason = block or finish or "output did not match the expected structure"
        raise LLMError(f"{model} did not return a usable result ({reason}).") from exc


EMBED_BATCH = 100  # max texts per embed request
# Free tier allows 30k embedding tokens a minute; keep each request well under it.
EMBED_BATCH_TOKENS = 20_000


def _batches(texts: list[str]) -> list[list[str]]:
    """Split texts into requests limited by count and by rough token size (~4 chars per token)."""
    batches, current, tokens = [], [], 0
    for text in texts:
        size = len(text) // 4 + 1
        if current and (len(current) == EMBED_BATCH or tokens + size > EMBED_BATCH_TOKENS):
            batches.append(current)
            current, tokens = [], 0
        current.append(text)
        tokens += size
    return batches + [current] if current else batches
MAX_RATE_LIMIT_RETRIES = 2
MAX_RETRY_WAIT = 65.0  # seconds; per-minute quotas reset within this


def _retry_delay(exc) -> float | None:
    """Seconds Gemini asked us to wait ("Please retry in 39.3s"), if short enough to wait out."""
    match = re.search(r"retry in ([\d.]+)s", str(exc.message or ""))
    if not match:
        return None
    delay = float(match.group(1)) + 1
    return delay if delay <= MAX_RETRY_WAIT else None


async def embed(texts: list[str], *, task_type: str, dims: int = 768) -> list[list[float]]:
    """Embed texts with Gemini. task_type: RETRIEVAL_DOCUMENT or RETRIEVAL_QUERY."""
    from google.genai import errors, types

    vectors: list[list[float]] = []
    for batch in _batches(texts):
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                response = await get_client().aio.models.embed_content(
                    model=get_embedding_model(),
                    contents=batch,
                    config=types.EmbedContentConfig(output_dimensionality=dims, task_type=task_type),
                )
                break
            except errors.APIError as exc:
                delay = _retry_delay(exc)
                if exc.code == 429 and delay is not None and attempt < MAX_RATE_LIMIT_RETRIES:
                    log.info("Embedding rate limited; waiting %.0fs", delay)
                    await asyncio.sleep(delay)
                    continue
                cls = LLMRateLimited if exc.code == 429 else LLMError
                raise cls(f"Gemini embedding failed ({exc.code}): {exc.message}") from exc
        vectors += [e.values for e in response.embeddings]
    if len(vectors) != len(texts):
        raise LLMError(f"Expected {len(texts)} embeddings, got {len(vectors)}.")
    return vectors


async def extract(*, system: str, user_content: str, schema: type[T]) -> T:
    """Ask Gemini for JSON validated against `schema`, trying each configured model in turn."""
    from google.genai import errors

    models = _models()
    last_error: LLMError | None = None
    for model in models:
        try:
            return await _extract_once(model, system, user_content, schema)
        except errors.APIError as exc:
            if exc.code == 429:
                last_error = LLMRateLimited("Gemini is rate limiting requests; try again shortly.")
            else:
                last_error = LLMError(f"Gemini request failed ({exc.code}): {exc.message}")
            last_error.__cause__ = exc
            if exc.code not in _FALLBACK_CODES:
                raise last_error
        except httpx2.TransportError as exc:  # timeout or network failure
            if isinstance(exc, httpx2.TimeoutException):
                _timed_out[model] = time.monotonic()
            last_error = LLMError(f"Gemini request to {model} failed: {type(exc).__name__}")
            last_error.__cause__ = exc
        except LLMError as exc:
            last_error = exc
        log.warning("Model %s failed (%s); trying next model if any.", model, last_error)
    raise last_error


async def search_grounded(prompt: str) -> list[tuple[str, str, str]]:
    """Ask Gemini with Google Search. Returns only the statements Google ties to a web source,
    as (statement, source url, source title). Statements without grounding are dropped."""
    from google.genai import errors, types

    last_error: LLMError | None = None
    for model in _models():
        try:
            response = await get_client().aio.models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())],
                                                   temperature=0),
            )
        except errors.APIError as exc:
            cls = LLMRateLimited if exc.code == 429 else LLMError
            last_error = cls(f"Gemini search failed ({exc.code}): {exc.message}")
            if exc.code not in _FALLBACK_CODES:
                raise last_error from exc
            continue
        except httpx2.TransportError as exc:
            if isinstance(exc, httpx2.TimeoutException):
                _timed_out[model] = time.monotonic()
            last_error = LLMError(f"Gemini search to {model} failed: {type(exc).__name__}")
            continue
        meta = response.candidates[0].grounding_metadata if response.candidates else None
        if not meta or not meta.grounding_supports or not meta.grounding_chunks:
            return []
        out, seen = [], set()
        for support in meta.grounding_supports:
            text = (support.segment.text or "").strip() if support.segment else ""
            indices = support.grounding_chunk_indices or []
            if not text or not indices or text in seen:
                continue
            chunk = meta.grounding_chunks[indices[0]]
            if chunk.web and chunk.web.uri:
                seen.add(text)
                out.append((text, chunk.web.uri, chunk.web.title or ""))
        return out
    raise last_error or LLMError("No Gemini model configured.")
