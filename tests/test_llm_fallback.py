import asyncio

import pytest
from google.genai import errors
from pydantic import BaseModel

from app import llm


class Out(BaseModel):
    ok: bool


def api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"code": code, "message": f"err {code}", "status": "X"}})


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "primary, backup")

    def _run(behaviour: dict):
        calls = []

        async def fake_once(model, system, user_content, schema):
            calls.append(model)
            result = behaviour[model]
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(llm, "_extract_once", fake_once)
        try:
            return asyncio.run(llm.extract(system="s", user_content="u", schema=Out)), calls
        except llm.LLMError as exc:
            return exc, calls

    return _run


def test_primary_used_when_it_works(run):
    result, calls = run({"primary": Out(ok=True), "backup": Out(ok=False)})
    assert result.ok and calls == ["primary"]


@pytest.mark.parametrize("failure", [api_error(404), api_error(429), api_error(503), llm.LLMError("bad output")])
def test_falls_back_on_retryable_failure(run, failure):
    result, calls = run({"primary": failure, "backup": Out(ok=True)})
    assert result.ok and calls == ["primary", "backup"]


def test_bad_request_does_not_fall_back(run):
    result, calls = run({"primary": api_error(400), "backup": Out(ok=True)})
    assert isinstance(result, llm.LLMError) and calls == ["primary"]


def test_rate_limit_on_all_models_reported(run):
    result, calls = run({"primary": api_error(429), "backup": api_error(429)})
    assert isinstance(result, llm.LLMRateLimited) and calls == ["primary", "backup"]


def test_timeout_falls_back(run):
    import httpx2
    result, calls = run({"primary": httpx2.ReadTimeout("slow"), "backup": Out(ok=True)})
    assert result.ok and calls == ["primary", "backup"]


def test_a_busy_model_gets_another_chance_when_the_other_hangs(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "light,main")
    monkeypatch.setattr(llm, "_timed_out", {})
    monkeypatch.setattr(llm, "LAST_RETRIES", (0.01, 0.01))
    calls = []

    async def once(model, *a):
        calls.append(model)
        if model == "main":
            raise TimeoutError()
        if calls.count("light") < 3:
            raise api_error(503)
        return Out(ok=True)
    monkeypatch.setattr(llm, "_extract_once", once)
    assert asyncio.run(llm.extract(system="s", user_content="u", schema=Out)).ok
    assert calls == ["light", "main", "light", "light"]


def test_a_short_rate_limit_is_waited_out(run, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    monkeypatch.setattr(llm, "_timed_out", {})
    limited = errors.APIError(429, {"error": {"code": 429, "message": "Please retry in 20.0s.", "status": "X"}})
    result, calls = run({"primary": limited, "backup": TimeoutError()})
    assert isinstance(result, llm.LLMError) and calls == ["primary", "backup", "primary", "primary"] and waits == [21.0, 21.0]
