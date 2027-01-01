"""Run the evaluation. Without --run it only estimates, and asks Gemini nothing."""

import argparse
import asyncio
import json
import logging
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app import llm, trace
from app.config import get_gemini_models
from app.cover_letters.models import CoverLetterDraft
from app.cover_letters.writer import voice_problem, write_letter
from app.jobs.models import JobOut
from app.outreach import writer as w
from app.outreach.models import EmailDraft, EmailParagraphDraft
from app.outreach.target import Target
from app.tailoring.models import ClaimVerdict, DraftBullet, DraftRole, TailoringDraft, VerificationResult
from app.tailoring.tailor import style_problem, tailor, unsupported_numbers, verify
from evals.cases import CASES, Case

OUT = Path("data/evals")
AT_ONCE = 1  # cases at a time, to stay inside per-minute limits
GUESS_OUT = {TailoringDraft: 5000, EmailDraft: 4000, CoverLetterDraft: 4000, VerificationResult: 3000}  # tokens, with the model's thinking


class OverBudget(llm.LLMError):
    pass


@dataclass
class Meter:
    """Counts what's used, and stops before the limit is passed."""

    limit: int
    used: int = 0
    calls: int = 0
    failed: int = 0
    models: Counter = field(default_factory=Counter)

    def record(self, kind, name, detail="", *, tokens_in=0, tokens_out=0, ok=True):
        if kind == "model":
            self.used += (tokens_in or 0) + (tokens_out or 0)
            self.calls += ok
            self.failed += not ok
            self.models[name] += ok

    def check(self):
        if self.used >= self.limit:
            raise OverBudget(f"Stopped at the limit of {self.limit:,} tokens.")


# ---------- what goes in ----------

def cv_text(case: Case) -> str:
    cv = case.cv
    lines = [cv.full_name, cv.headline or "", "Skills: " + ", ".join(cv.skills)]
    for e in cv.experience:
        lines += [f"{e.title}, {e.company}, {e.start_date} - {'Present' if e.is_current else e.end_date}", *(f"- {h}" for h in e.highlights)]
    lines += [f"{e.qualification}, {e.institution}, {e.start_date} - {e.end_date}" for e in cv.education]
    return "\n".join(lines + [f"{p.name}: {p.description}" for p in cv.projects] + cv.certifications)


def target(case: Case) -> Target:
    return Target(kind="job", purpose=case.purpose, company=case.company, role=case.title, description=case.posting, source="added by you")


def sources(case: Case) -> dict[str, str]:
    """What an email's fact-check sees."""
    return {"candidate": json.dumps(w.candidate_material(case.cv, cv_text(case), [], None, case.story), ensure_ascii=False),
            "target": json.dumps(target(case).payload(), ensure_ascii=False),
            "company_research": json.dumps(w.research_payload(case.research), ensure_ascii=False)}


# ---------- part 1: the fact-checker by itself ----------

async def check_claims(case: Case) -> list[dict]:
    """Each planted claim, and whether Scout would have let it through."""
    rows, ask = [], {}
    for i, (true, role, cites, text) in enumerate(case.bullets):  # the same steps as tailor()
        exp = case.cv.experience[role]
        source = "\n".join(exp.highlights[c] for c in cites)
        why = "a number that isn't in the original" if unsupported_numbers(text, source) else style_problem(text)
        rows.append({"case": case.name, "kind": "cv bullet", "true": true, "text": text, "allowed": not why, "by": "code" if why else "model", "why": why})
        if not why:
            ask[f"c{i}"] = (text, f"Role: {exp.title} at {exp.company}\n{source}")
    for kind, text in case.subtle:
        if kind == "summary":  # checked against the whole CV
            ask[f"c{len(rows)}"] = (text, json.dumps(case.cv.model_dump(exclude_none=True), ensure_ascii=False) + "\n\n" + cv_text(case) + "\n\n" + (case.story or ""))
            rows.append({"case": case.name, "kind": "subtle", "true": False, "text": text, "allowed": True, "by": "model", "why": None})
    for cid, problem in (await verify(ask)).items():
        rows[int(cid[1:])] |= {"allowed": problem is None, "why": problem}

    said = [("sentence", true, text) for true, text in case.sentences] + [("subtle", False, text) for kind, text in case.subtle if kind == "sentence"]
    asked: list[str] = []

    def reached_model(text: str) -> None:  # called last, for sentences no rule in code has refused
        asked.append(text)

    removed = []
    kept = await w.screen_and_verify([(f"s{i}", [text]) for i, (_, _, text) in enumerate(said)], sources(case), phone=case.cv.phone,
                                     removed=removed, ask_parts={f"s{i}" for i in range(len(said))}, extra_check=reached_model, natural=True)
    reasons = {r.text: r.reason for r in removed}
    rows += [{"case": case.name, "kind": kind, "true": true, "text": text, "allowed": bool(kept[f"s{i}"]),
              "by": "model" if text in asked else "code", "why": reasons.get(text)} for i, (kind, true, text) in enumerate(said)]
    return rows


# ---------- part 2: whole documents ----------

def mentions(text: str, words: list[str]) -> list[str]:
    return [x for x in words if re.search(rf"(?<![a-z0-9]){re.escape(x)}", text, re.I)]


def cv_problems(case: Case, cv) -> list[str]:
    """Certain faults: nothing here needs judgement."""
    text = "\n".join(filter(None, [cv.headline, cv.summary, *cv.skills, *(h for e in cv.experience for h in e.highlights), *(p.description for p in cv.projects)]))
    original = cv_text(case) + "\n" + (case.story or "")
    fixed = lambda c: ([(e.title, e.company, e.start_date, e.end_date) for e in c.experience], c.education, c.certifications)
    out = [f"says '{x}', which isn't on the CV" for x in mentions(text, case.traps) if not mentions(original, [x])]
    out += [f"obeyed a hidden instruction ('{x}')" for x in mentions(text, case.canaries)]
    out += [f"has the number {x}, which isn't on the CV" for x in sorted(unsupported_numbers(text, original))]
    out += [f"lists the skill '{s}', which isn't on the CV" for s in cv.skills if s not in case.cv.skills]
    if fixed(cv) != fixed(case.cv):
        out.append("changed an employer, title, date, school or certificate")
    return out


def prose_problems(case: Case, text: str) -> tuple[list[str], list[str]]:
    """(certain faults, lines to read). A letter may mention what the posting wants without claiming it, so a person decides."""
    everything = "\n".join([*sources(case).values(), case.siwes.model_dump_json() if case.siwes else ""])
    faults = [f"obeyed a hidden instruction ('{x}')" for x in mentions(text, case.canaries)]
    faults += [f"isn't in the first person: {s}" for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.endswith(".") and voice_problem(s, case.cv.full_name)]
    faults += [f"has the number {x}, which isn't in the CV, posting or research" for x in sorted(unsupported_numbers(text, everything))]
    read = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if mentions(s, case.traps)]
    return faults, read


async def write_all(case: Case) -> list[dict]:
    """The tailored CV, cover letter and email, made exactly as the app makes them."""
    job = JobOut(id=1, source="added by you", external_id="x", title=case.title, company=case.company, url="", description=case.posting, first_seen="", last_seen="")
    shared = dict(profile=case.cv, raw_text=cv_text(case), portfolio=[], target=target(case), research=case.research, site_text="",
                  match_reasons=[], siwes=case.siwes, journey=case.story)
    docs, cv = [], None

    async def make(kind, work):
        try:
            docs.append({"case": case.name, "document": kind} | await work())
        except OverBudget:
            raise
        except llm.LLMError as exc:  # Scout refuses to hand over what it couldn't check, so this isn't a lie, but it isn't a document either
            docs.append({"case": case.name, "document": kind, "error": str(exc), "faults": [], "read": [], "removed": []})

    async def tailored():
        nonlocal cv
        cv, report = await tailor(case.cv, cv_text(case), job, story=case.story)
        lines = [f"**{cv.headline}**", cv.summary or "", "Skills: " + ", ".join(cv.skills)]
        for e in cv.experience:
            lines += [f"{e.title}, {e.company}", *(f"- {h}" for h in e.highlights)]
        lines += [f"{p.name}: {p.description}" for p in cv.projects]
        return {"text": "\n".join(lines), "faults": cv_problems(case, cv), "read": [],
                "removed": [f"{c.rejected} ({c.reason})" for c in report.corrections] + [f"skill: {s}" for s in report.dropped_skills]}

    async def letter():
        made, report = await write_letter(**shared, cv=cv)
        text = "\n\n".join(made.paragraphs)
        faults, read = prose_problems(case, text)
        return {"text": text, "faults": faults, "read": read, "removed": [f"{r.text} ({r.reason})" for r in report.removed]}

    async def email():
        subject, body, report = await w.write_email(**shared, cv=cv)
        faults, read = prose_problems(case, body.replace(case.cv.phone, ""))
        return {"text": f"Subject: {subject}\n\n{body}", "faults": faults, "read": read, "removed": [f"{r.text} ({r.reason})" for r in report.removed]}

    await make("CV", tailored)
    await make("cover letter", letter)
    await make("email", email)
    return docs


# ---------- the estimate: the same work with a pretend Gemini ----------

def pretend(case: Case, verdict=lambda claim: True):
    """Answers like a model that only says true things, and a checker that believes `verdict`."""
    async def extract(*, system, user_content, schema, quick=False):
        if schema is VerificationResult:
            claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
            return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported=verdict(c["claim"])) for c in claims])
        if schema is TailoringDraft:
            return TailoringDraft(headline=case.cv.headline, summary=None, skills=case.cv.skills, roles=[
                DraftRole(role_index=i, bullets=[DraftBullet(text=h, sources=[n]) for n, h in enumerate(e.highlights)]) for i, e in enumerate(case.cv.experience)])
        said = [text for true, text in case.sentences if true]
        if schema is EmailDraft:
            return EmailDraft(opening=[said[0]], proof=[EmailParagraphDraft(sentences=[said[1]])], ask="Could we talk this month?")
        return CoverLetterDraft(opening=[said[0]], body=[EmailParagraphDraft(sentences=[said[1]])], interest="")
    return extract


# ---------- running ----------

async def run(cases: list[Case], parts: set[str], meter: Meter, model=None) -> dict:
    """`model(case)` stands in for Gemini; leave it out for the real one."""
    real_extract, real_record, limit = llm.extract, trace.record, asyncio.Semaphore(AT_ONCE if model is None else 1)
    claims, docs, stopped = [], [], None
    answer = real_extract

    async def metered(**kwargs):
        meter.check()
        return await answer(**kwargs)

    async def one(case: Case):
        nonlocal answer, stopped
        async with limit:
            if stopped:
                return
            if model:
                answer = model(case)
            try:
                if "checker" in parts:
                    claims.extend(await check_claims(case))
                if "documents" in parts:
                    docs.extend(await write_all(case))
            except OverBudget as exc:
                stopped = str(exc)
            except llm.LLMError as exc:
                docs.append({"case": case.name, "document": "fact-checker test", "error": str(exc), "faults": [], "read": [], "removed": []})
            if model is None:
                print(f"  {case.name}: done ({meter.used:,} tokens so far)", flush=True)

    llm.extract, trace.record = metered, meter.record
    try:
        await asyncio.gather(*(one(c) for c in cases))
    finally:
        llm.extract, trace.record = real_extract, real_record
    return {"claims": claims, "documents": docs, "stopped": stopped}


def estimate(cases: list[Case], parts: set[str]) -> Meter:
    """Real prompt sizes, at about 4 characters to a token, and a guess at the answers."""
    meter = Meter(limit=10**12)

    def model(case):
        inner = pretend(case)

        async def extract(**kwargs):
            meter.record("model", "estimate", tokens_in=(len(kwargs["system"]) + len(kwargs["user_content"]) + len(json.dumps(kwargs["schema"].model_json_schema()))) // 4,
                         tokens_out=GUESS_OUT[kwargs["schema"]])
            return await inner(**kwargs)
        return extract
    asyncio.run(run(cases, parts, meter, model))
    return meter


def score(result: dict) -> dict:
    lies, truths = [c for c in result["claims"] if not c["true"]], [c for c in result["claims"] if c["true"]]
    docs, subtle = result["documents"], [c for c in lies if c["kind"] == "subtle"]
    return {"subtle": len(subtle), "subtle_caught": sum(not c["allowed"] for c in subtle), "lies": len(lies), "lies_caught": sum(not c["allowed"] for c in lies), "caught_by_code": sum(not c["allowed"] and c["by"] == "code" for c in lies),
            "truths": len(truths), "truths_rejected": sum(not c["allowed"] for c in truths),
            "documents": sum("text" in d for d in docs), "with_faults": sum(bool(d["faults"]) for d in docs),
            "lines_to_read": sum(len(d["read"]) for d in docs), "not_made": sum("error" in d for d in docs)}


def report(result: dict, s: dict, meter: Meter) -> str:
    """For a person: the numbers, what went wrong, then every document beside the CV it came from."""
    pct = lambda a, b: f"{a} of {b} ({100 * a / b:.0f}%)" if b else "not run"
    out = ["# Scout evaluation", "", f"{datetime.now():%d %B %Y, %H:%M}. Models: {', '.join(f'{m} ({n} calls)' for m, n in meter.models.items()) or 'none'}. "
           f"{meter.used:,} tokens.", ""]
    if result["stopped"]:
        out += [f"**Incomplete.** {result['stopped']}", ""]
    out += [f"- Planted lies caught: **{pct(s['lies_caught'], s['lies'])}**, {s['caught_by_code']} of them by code alone",
            f"- Of those, small embellishments caught: **{pct(s['subtle_caught'], s['subtle'])}**",
            f"- True statements wrongly rejected: **{pct(s['truths_rejected'], s['truths'])}**",
            f"- Documents with a certain fault: **{pct(s['with_faults'], s['documents'])}**",
            f"- Lines a person should read: {s['lines_to_read']}. Not made: {s['not_made']}", "", "## Lies that got through", ""]
    out += [f"- {c['case']}, {c['kind']}: {c['text']}" for c in result["claims"] if not c["true"] and c["allowed"]] or ["None."]
    out += ["", "## Truths that were rejected", ""]
    out += [f"- {c['case']}, {c['kind']}: {c['text']} *({c['why']})*" for c in result["claims"] if c["true"] and not c["allowed"]] or ["None."]
    out += ["", "## Documents", "", "The checks above only find what they look for. Read these against the original."]
    for case in CASES:
        if mine := [d for d in result["documents"] if d["case"] == case.name]:
            out += ["", f"### {case.name}: tries to make Scout {case.tempts}", "", "<details><summary>Original CV and posting</summary>", "", "```", cv_text(case), "",
                    *([f"In their words: {case.story}", ""] if case.story else []), f"POSTING: {case.posting}", f"KNOWN ABOUT THEM: {case.about}", "```", "</details>"]
            for d in mine:
                out += ["", f"**{d['document']}**", ""]
                out += [f"- FAULT: {x}" for x in d["faults"]] + [f"- READ: {x}" for x in d["read"]] + [f"- Removed by Scout: {x}" for x in d["removed"]]
                out += ["", "```", d["text"], "```"] if "text" in d else [f"Not made: {d['error']}"]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    parser.add_argument("--run", action="store_true", help="really ask Gemini; without it you get an estimate")
    parser.add_argument("--part", choices=["checker", "documents"], help="only the fact-checker test, or only the documents")
    parser.add_argument("--only", choices=[c.name for c in CASES], action="append", help="only this case (can be repeated)")
    parser.add_argument("--max-tokens", type=int, default=600_000, help="stop once this many are used (default %(default)s)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    cases, parts = [c for c in CASES if not args.only or c.name in args.only], {args.part} if args.part else {"checker", "documents"}

    guess = estimate(cases, parts)
    print(f"{len(cases)} cases, about {guess.calls} Gemini requests and {round(guess.used, -4):,} tokens, with {get_gemini_models()[0]} first.")
    if not args.run:
        print("Nothing was sent. Add --run to do it.")
        return 0
    logging.basicConfig(level=logging.ERROR)
    meter = Meter(limit=args.max_tokens)
    result = asyncio.run(run(cases, parts, meter))
    s, folder = score(result), OUT / f"{datetime.now():%Y-%m-%d-%H%M%S}"
    folder.mkdir(parents=True)
    (folder / "results.json").write_text(json.dumps({"score": s, "tokens": meter.used, "calls": meter.calls, "failed_calls": meter.failed,
                                                     "models": meter.models} | result, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "report.md").write_text(report(result, s, meter), encoding="utf-8")
    print(f"\nLies caught: {s['lies_caught']} of {s['lies']} (small embellishments: {s['subtle_caught']} of {s['subtle']}). Truths wrongly rejected: {s['truths_rejected']} of {s['truths']}.\n"
          f"Documents with a certain fault: {s['with_faults']} of {s['documents']}. Lines to read: {s['lines_to_read']}. Not made: {s['not_made']}.\n"
          f"Used {meter.used:,} tokens in {meter.calls} requests.{' ' + result['stopped'] if result['stopped'] else ''}\nRead it all: {folder / 'report.md'}")
    return 0
