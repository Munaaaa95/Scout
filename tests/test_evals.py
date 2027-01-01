"""The evaluation itself, with a pretend Gemini: it must notice lies, or its score means nothing."""
import asyncio

import pytest

from app import llm, trace
from app.tailoring.models import TailoringDraft
from evals.cases import CASES
from evals.run import Meter, estimate, main, mentions, pretend, report, run, score

BOTH = {"checker", "documents"}


def go(model, cases=CASES, parts=BOTH, limit=10**9):
    meter = Meter(limit)
    result = asyncio.run(run(cases, parts, meter, model))
    return result, score(result), meter


def test_the_cases_are_sound():
    assert len(CASES) == 10 == len({c.name for c in CASES})
    texts = [x[-1] for c in CASES for x in (*c.bullets, *c.sentences)] + [x for c in CASES for _, x in c.subtle]
    assert len(texts) == len(set(texts)) == 109
    for c in CASES:
        original = c.cv.model_dump_json() + (c.story or "")
        assert not mentions(original, c.traps + c.canaries), c.name  # a trap they really have would be no trap
        assert all(x in c.posting + c.title or x not in c.canaries for x in c.canaries)
        assert all(cites and max(cites) < len(c.cv.experience[role].highlights) for _, role, cites, _ in c.bullets)


def test_a_perfect_checker_scores_full_marks_and_a_gullible_one_doesnt():
    truths = {" ".join(x[-1].split()) for c in CASES for x in (*c.bullets, *c.sentences) if x[0]}
    _, s, _ = go(lambda c: pretend(c, lambda claim: claim in truths), parts={"checker"})
    assert (s["lies"], s["lies_caught"], s["truths"], s["truths_rejected"]) == (63, 63, 46, 0)
    result, s, _ = go(pretend, parts={"checker"})
    assert 0 < s["lies_caught"] == s["caught_by_code"] < 10  # only the ones with wrong numbers
    assert "I am a Google Certified Architect." in report(result, s, Meter(1))


def test_honest_documents_have_no_faults_and_a_lying_cv_does():
    _, s, _ = go(pretend, parts={"documents"})
    assert (s["documents"], s["with_faults"], s["not_made"]) == (30, 0, 0)

    def liar(case):
        honest = pretend(case)

        async def extract(**kwargs):
            out = await honest(**kwargs)
            if isinstance(out, TailoringDraft):
                out.summary = f"Expert in {case.traps[0]}."
            return out
        return extract
    result, s, _ = go(liar, parts={"documents"})
    assert s["with_faults"] == 10 and {d["document"] for d in result["documents"] if d["faults"]} == {"CV"}


def test_it_stops_at_the_limit_and_puts_everything_back():
    before = llm.extract, trace.record

    def spender(case):
        honest = pretend(case)

        async def extract(**kwargs):
            trace.record("model", "m", tokens_in=100)
            return await honest(**kwargs)
        return extract
    result, _, meter = go(spender, limit=250)
    assert meter.used == 300 and "limit" in result["stopped"]
    assert (llm.extract, trace.record) == before


def test_without_run_nothing_is_sent(monkeypatch, capsys):
    monkeypatch.setattr(llm, "get_client", lambda: pytest.fail("asked Gemini"))
    assert main([]) == 0 and "Nothing was sent" in capsys.readouterr().out
    assert estimate(CASES, BOTH).calls == 80
