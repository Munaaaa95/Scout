"""Cold-email review queue: write, review and edit, approve, then send through Gmail.

Follows Scout's email rules (app/prompts/email_rules.md):
- every email waits for your approval of that exact version, unless you turn on
  auto-send (PUT /settings), which approves and sends emails that pass every check;
  emails Scout can't settle on its own still wait for you;
- auto-send tries again later when the daily cap is reached or Gmail isn't connected, but
  never when an email might already have gone out: those wait for you;
- auto-send works on weekdays in business hours and leaves a random gap between emails;
- pausing stops every send at once, and reporting a bounce pauses automatically;
- any edit puts an approved email back to draft, and sending always rebuilds the Gmail
  draft from the approved text;
- no passwords, ID or account numbers, and no leftover placeholders, can be approved;
- a CV (and cover letter) is attached only when the posting asks for one by email,
  unless you choose to; PDF unless the posting asks for Word;
- the first email to any company always needs your approval, and an address is checked
  (does its domain accept mail?) before anything goes to it;
- never the same company or address twice about the same job or request, nobody on the
  do-not-contact list, and only a few sends a day from your own account.
"""

import asyncio
import logging
import random
import re
import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from app import audit, llm, owner, settings_store, who
from app.config import get_settings
from app.cover_letters import repository as letters
from app.cover_letters.render import render as render_letter
from app.deps import confirmed_profile, get_conn
from app.outreach import after_sending, contacts, gmail, repository, uploads
from app.outreach.models import (
    BatchRequest, BatchResult, BlockedOut, BlockRequest, CompanyResearch, OutreachEdit, OutreachOut, OutreachRequest, Status,
)
from app.outreach.research import (
    find_recipients, posting_requests_cv, posting_wants_cover_letter, posting_wants_docx, research, website_for,
)
from app.outreach.target import Target, TargetNotFound, load_target
from app.outreach.writer import PLACEHOLDER, sensitive_problem, swap_attachment_line, write_email
from app.profile import facts
from app.profile import repository as profiles
from app.profile.models import ProfileOut
from app.tailoring import repository as tailored
from app.tailoring import service as tailoring
from app.tailoring.render import MEDIA_TYPES, filename, render

router = APIRouter(tags=["outreach"])
log = logging.getLogger(__name__)

EDITABLE = ("draft", "approved")
BUSINESS_HOURS = range(9, 17)  # auto-send only; this computer's local time
AUTO_GAP_MINUTES = (5, 20)
RETRY_EVERY = 600  # seconds between attempts to send auto-approved emails that had to wait
RETRY_NOTE = " Scout will try again automatically."
INTERRUPTED = ("Scout stopped while sending this email, so it may or may not have gone out. Check your Gmail Sent "
               "folder: if it's there, discard this one; if not, send it again.")
COLD_ATTACHMENT_WARNING = ("A CV is attached although the posting didn't ask for one by email. The email rules "
                           "advise against attachments on a cold first contact (they may be treated as spam).")


class OutreachError(Exception):
    def __init__(self, status: int, message: str, *, retry: bool = False):
        """retry: the email definitely wasn't sent, and trying again later could work."""
        super().__init__(message)
        self.status, self.message, self.retry = status, message, retry


def _http(exc: OutreachError) -> HTTPException:
    return HTTPException(exc.status, exc.message)


def _get(conn: sqlite3.Connection, outreach_id: str) -> OutreachOut:
    found = repository.get(conn, outreach_id)
    if not found:
        raise HTTPException(404, "Email not found.")
    return found


def _target_of(conn: sqlite3.Connection, o: OutreachOut) -> Target:
    return load_target(conn, o.profile_id, o.job_id, o.company_id)


def _resume_link(conn: sqlite3.Connection, profile_id: str) -> str | None:
    found = profiles.get(conn, profile_id)
    return found.preferences.resume_link if found else None


def _requested(target: Target, to_source: str | None) -> bool:
    """Did the posting ask for a CV by email, to this address?"""
    return to_source == "job posting" and posting_requests_cv(target.description)


# ---------- drafting (shared by the API, uploaded company lists and auto-send) ----------

async def draft_outreach(
    conn: sqlite3.Connection, profile: ProfileOut, target: Target, *, to: str | None = None,
    to_source: str | None = None, to_name: str | None = None, company_url: str | None = None,
    attach_cv: bool | None = None, tailored_cv_id: str | None = None, cv_requested: bool = False,
) -> OutreachOut:
    """Research, write, check and store one email; then auto-send it if that's on and it passes.

    Raises OutreachError, or llm.LLMError if the email can't be written."""
    if to and repository.is_blocked(conn, to):
        raise OutreachError(409, f"{to} is on your do-not-contact list.")
    if tailored_cv_id:
        t = tailored.get(conn, tailored_cv_id)
        if not t or t.profile_id != profile.id:
            raise OutreachError(404, "Tailored CV not found for this profile.")
        if (t.job_id, t.company_id) != (target.job_id, target.company_id):
            raise OutreachError(400, "That tailored CV was made for a different job or company.")
    # The tailored CV supplies wording either way; whether it's attached follows the email rules.
    explicit_cv = tailored_cv_id is not None
    tailored_cv_id = tailored_cv_id or repository.latest_tailored_cv(conn, profile.id, target.job_id, target.company_id)
    cv = tailored.get(conn, tailored_cv_id).cv if tailored_cv_id else None

    recipients = find_recipients(target.description)
    allowed = [r for r in recipients if not repository.is_blocked(conn, r)]
    if to:
        to_source = to_source or "you"
    elif allowed:
        to, to_source = allowed[0], "job posting"
    company_url = company_url or (target.url if target.kind == "company" else None) or website_for(to)

    requested = cv_requested or _requested(target, to_source)
    # Uploading a resume means "send it with my emails". What goes out is a version tailored to this job or company;
    # the uploaded file itself is only for when that can't be made.
    on_file = uploads.current(conn, profile.id, "resume") if attach_cv is not False else None
    wants_cv = attach_cv if attach_cv is not None else (requested or explicit_cv or bool(on_file))
    tailor_now = cv is None and on_file is not None and wants_cv

    async def look_up() -> tuple[CompanyResearch, str]:
        try:
            return await research(target, company_url, recipients)
        except llm.LLMError as exc:  # research is a nice-to-have; write from the posting alone
            return CompanyResearch(website=company_url, recipients_found=recipients, site_error=f"Couldn't research the company: {exc}"), ""

    async def tailor_for(known: CompanyResearch | None) -> str | None:
        """Tailor the CV. Returns why it couldn't be, if it couldn't."""
        nonlocal cv, tailored_cv_id
        try:
            made = await tailoring.make(conn, profile, target, known)
        except llm.LLMError as exc:
            return str(exc)
        cv, tailored_cv_id = made.cv, made.id
        return None

    tailor_problem = None
    if tailor_now and target.kind == "job":  # the posting is enough to tailor from, so do both at once
        (found, site_text), tailor_problem = await asyncio.gather(look_up(), tailor_for(None))
    else:
        found, site_text = await look_up()
        if tailor_now:
            tailor_problem = await tailor_for(found)
    attached = bool(wants_cv and cv is not None)
    resume = on_file if not attached else None
    letter_id = repository.latest_cover_letter(conn, profile.id, target.job_id, target.company_id)
    letter_attached = bool((attached or resume) and letter_id and posting_wants_cover_letter(target.description))
    from_site = next((c for c in found.contacts if not repository.is_blocked(conn, c.text)), None)
    if not to and from_site:
        to, to_source = from_site.text, "company website"
    siwes = profile.preferences.siwes
    school_letter = uploads.current(conn, profile.id, "siwes") if target.purpose == "siwes" else None
    subject, text, report = await write_email(
        profile=profile.profile, raw_text=profiles.get_raw_text(conn, profile.id) or "",
        portfolio=profile.portfolio, target=target, research=found, site_text=site_text, cv=cv,
        match_reasons=repository.match_reasons(conn, profile.id, target.job_id),
        attached=attached or bool(resume), letter_attached=letter_attached, to_name=to_name, siwes=siwes,
        journey=profile.preferences.story, resume_link=profile.preferences.resume_link, voice=profile.preferences.voice, siwes_letter=bool(school_letter),
    )
    if target.purpose == "siwes" and not school_letter:
        report.warnings.append("Your school's SIWES letter isn't attached, because you haven't added one. Upload it in Settings, "
                               "then choose Attach SIWES letter here.")

    for sentence in report.basis:
        for e in sentence.evidence:
            if fact := facts.locate(e.quote, profile.profile, profile.fact_ids):
                e.fact_id = fact.id
    contact = await contacts.check(to, to_source) if to else None
    if contact and contact.status != "valid":
        report.hold_reasons.append(f"{to}: {contact.detail}")
    if to_source == "company website":
        report.hold_reasons.append(f"{to} is printed on {from_site.source_url}. Check it's the right place to write to.")
    elif to_source == "job posting" and target.source == "web search":
        report.hold_reasons.append(f"{to} came from a page found by web search. Check it belongs to this job.")

    if not to:
        why = "every address in it is on your do-not-contact list" if recipients else "no email address was given"
        where = f" The posting takes applications at {target.url}." if target.kind == "job" and target.url else ""
        report.hold_reasons.append(f"No recipient: {why}.{where} Add one before approving.")
    if resume:
        report.warnings.append(f"Your uploaded resume is attached as it is, because Scout couldn't tailor it: {tailor_problem} "
                               "You can tailor your CV and attach that instead.")
    elif requested and cv is None:
        report.warnings.append(
            "The posting asks for a CV by email, but there's no tailored CV for this job yet. Tailor one, then attach "
            "it to this email.")
    if requested and posting_wants_cover_letter(target.description) and not letter_id:
        report.warnings.append("The posting asks for a cover letter. Write one, then attach it "
                               "to this email.")
    if attached and not requested and not on_file:
        report.warnings.append(COLD_ATTACHMENT_WARNING)
        report.hold_reasons.append("An unrequested attachment needs your decision.")
    if not to_name:
        report.warnings.append("The greeting is to the whole team. If you know who will read this, use their name.")
    if found.site_error:
        report.warnings.append(f"Company website not used: {found.site_error}")

    o = repository.create(
        conn, profile_id=profile.id, job_id=target.job_id, company_id=target.company_id, purpose=target.purpose,
        tailored_cv_id=tailored_cv_id if attached else None, cover_letter_id=letter_id if letter_attached else None,
        to=to, to_source=to_source, subject=subject, body=text, research=found, report=report, contact=contact,
        siwes_letter_id=school_letter.id if school_letter else None, resume_id=resume.id if resume else None,
    )
    audit.record(conn, profile.id, "Drafted an email", f"{target.company or 'Unknown company'}: {subject}")
    return await maybe_auto_send(conn, o)


def auto_hold(conn: sqlite3.Connection, now: datetime | None = None) -> str | None:
    """Why auto-send should wait right now, or None."""
    now = now or datetime.now().astimezone()
    if now.weekday() > 4 or now.hour not in BUSINESS_HOURS:
        return f"Auto-send works on weekdays from {BUSINESS_HOURS.start}:00 to {BUSINESS_HOURS.stop}:00."
    last = conn.execute("SELECT id, sent_at FROM outreach WHERE status = 'sent' AND profile_id IN (SELECT id FROM profiles WHERE user_id = ?)"
                        " ORDER BY sent_at DESC LIMIT 1", (who.me(),)).fetchone()
    if last:
        gap = random.Random(last["id"]).uniform(*AUTO_GAP_MINUTES)  # random, but the same each time it's checked
        if (now - datetime.fromisoformat(last["sent_at"])).total_seconds() < gap * 60:
            return "Auto-send leaves a few minutes between emails."
    return None


async def maybe_auto_send(conn: sqlite3.Connection, o: OutreachOut) -> OutreachOut:
    """With auto-send on, approve and send an email that passes every check. Otherwise leave it for review."""
    if not settings_store.get(conn).auto_send or o.status != "draft":
        return o
    if repository.first_to_company(conn, o):
        o.report.hold_reasons.append(f"This is the first email to {o.company or o.to}. Auto-send only writes to companies "
                                     "you've already approved an email to.")
        o = repository.update(conn, o.id, report=o.report.model_dump_json())
    weak = o.contact is None or o.contact.confidence < contacts.AUTO_SEND_CONFIDENCE
    if o.report.hold_reasons or weak or approval_problems(conn, o):
        return o  # needs a person
    if not repository.transition(conn, o.id, "draft", "approved", approved_at=repository.now(),
                                 approved_by="auto-send"):
        return _get(conn, o.id)
    try:
        if wait := auto_hold(conn):
            raise OutreachError(429, wait, retry=True)
        return await send_now(conn, _get(conn, o.id))
    except OutreachError as exc:  # stays approved, error recorded
        _record_failure(conn, o.id, exc)
        return _get(conn, o.id)


def _record_failure(conn: sqlite3.Connection, outreach_id: str, exc: OutreachError) -> None:
    repository.update(conn, outreach_id, error=exc.message + (RETRY_NOTE if exc.retry else ""),
                      auto_retry=int(exc.retry))


async def retry_waiting(conn: sqlite3.Connection) -> int:
    """Send batch-approved emails in turn, and auto-approved ones that had to wait (daily cap, Gmail not
    connected). Returns how many went out."""
    by_owner: dict[str, list[str]] = {}
    for outreach_id in repository.waiting_for_retry(conn):
        by_owner.setdefault(who.owner_of(conn, repository.get(conn, outreach_id).profile_id), []).append(outreach_id)
    sent = 0
    for user_id, ids in by_owner.items():  # one person's cap or Gmail trouble doesn't hold up anyone else
        with who.acting_as(user_id):
            try:
                sent += await _retry(conn, ids)
            except Exception:
                log.exception("Retrying one account's waiting emails failed")
    return sent


async def _retry(conn: sqlite3.Connection, ids: list[str]) -> int:
    sent = 0
    for outreach_id in ids:
        tier = settings_store.get(conn).tier
        o = repository.get(conn, outreach_id)
        if o.status != "approved" or tier < {"auto-send": 4, repository.BATCH: 3}.get(o.approved_by, 9):
            continue  # you edited, sent or discarded it meanwhile, or chose a stricter mode
        if problems := approval_problems(conn, o):  # e.g. added to the do-not-contact list since
            repository.update(conn, o.id, error=" ".join(problems), auto_retry=0)
            continue
        try:
            if wait := auto_hold(conn):
                raise OutreachError(429, wait, retry=True)
            await send_now(conn, o)
            sent += 1
        except OutreachError as exc:
            _record_failure(conn, o.id, exc)
            if exc.retry:
                break  # the cap or Gmail sign-in would stop the rest too
    return sent


async def retry_forever(conn: sqlite3.Connection) -> None:
    while True:
        try:
            await retry_waiting(conn)
        except Exception:  # one bad round mustn't end the retries
            log.exception("Retrying waiting emails failed")
        await asyncio.sleep(RETRY_EVERY)


def recover_interrupted(conn: sqlite3.Connection) -> None:
    """On startup: nothing can still be sending, so free emails stuck there."""
    if n := repository.recover_interrupted(conn, INTERRUPTED):
        log.warning("%d email(s) were interrupted while sending; check them in the review queue", n)


# ---------- approval ----------

def approval_problems(conn: sqlite3.Connection, o: OutreachOut) -> list[str]:
    """What must be fixed before an email can be approved."""
    problems = []
    if not o.to:
        problems.append("Add a recipient first.")
    elif repository.is_blocked(conn, o.to):
        problems.append(f"{o.to} is on your do-not-contact list.")
    if o.contact and o.contact.status == "invalid":
        problems.append(o.contact.detail)
    profile = profiles.get(conn, o.profile_id)
    phone = profile.profile.phone if profile else None
    for label, text in (("subject", o.subject), ("body", o.body)):
        if m := PLACEHOLDER.search(text):
            problems.append(f"The {label} still has a placeholder: {m.group(0)}")
        if problem := sensitive_problem(text, phone):
            problems.append(f"The {label} {problem}.")
    if not re.match(r"\s*(Dear|Hello|Hi|Good (morning|afternoon|day))\s+[^\n,]*\w,", o.body):
        problems.append('Start the email with a greeting, such as "Hello Ms Okafor," or "Hello Acme team,".')
    return problems


# ---------- sending ----------

def _attachments(conn: sqlite3.Connection, o: OutreachOut) -> list[tuple[str, bytes, str]]:
    target = _target_of(conn, o)
    fmt = "docx" if posting_wants_docx(target.description) else "pdf"
    out = []
    if o.tailored_cv_id:
        t = tailored.get(conn, o.tailored_cv_id)
        if not t:
            raise OutreachError(409, "The tailored CV for this email no longer exists; set attach_cv again.")
        out.append((filename(t.cv, fmt), render(t.cv, fmt), MEDIA_TYPES[fmt]))
    if o.cover_letter_id:
        letter = letters.get(conn, o.cover_letter_id)
        if not letter:
            raise OutreachError(409, "The cover letter for this email no longer exists.")
        out.append((filename(letter.letter, fmt, kind="Cover_Letter"), render_letter(letter.letter, fmt),
                    MEDIA_TYPES[fmt]))
    for file_id, label in ((o.resume_id, "resume"), (o.siwes_letter_id, "SIWES letter")):
        if file_id:
            found = uploads.attachment(conn, file_id, profiles.get(conn, o.profile_id).profile.full_name)
            if not found:
                raise OutreachError(409, f"The {label} for this email no longer exists. Attach it again.")
            out.append(found)
    return out


def _gmail_error(exc: Exception) -> OutreachError:
    if isinstance(exc, gmail.GmailNotConnected):
        return OutreachError(409, str(exc), retry=True)
    return OutreachError(502, str(exc))


async def send_now(conn: sqlite3.Connection, o: OutreachOut) -> OutreachOut:
    """Send an approved email, always as its owner: their Gmail, limits and settings. Raises OutreachError."""
    with who.acting_as(who.owner_of(conn, o.profile_id)):
        return await _send(conn, o)


async def _send(conn: sqlite3.Connection, o: OutreachOut) -> OutreachOut:
    if owner.is_blocked(conn, who.me()):
        raise OutreachError(403, "This account is blocked.")
    if o.status == "sent":
        raise OutreachError(409, "This email was already sent.")
    if o.status != "approved":
        raise OutreachError(409, f"Only approved emails can be sent; this one is {o.status}.")
    if settings_store.get(conn).tier == 1:
        raise OutreachError(409, "Scout is set to manual, so it doesn't send. Copy the email and send it yourself, or change "
                                 "how emails go out in Settings.")
    if settings_store.get(conn).paused:
        raise OutreachError(409, "Sending is paused. Turn it back on in Settings.", retry=True)
    if repository.is_blocked(conn, o.to):
        raise OutreachError(409, f"{o.to} is on your do-not-contact list.")
    if o.follow_up_of and after_sending.outcome_of(conn, o) not in after_sending.STILL_WAITING:
        raise OutreachError(409, "You've recorded an outcome for this application, so this follow-up won't be sent.")
    if repository.already_sent(conn, o):
        raise OutreachError(409, f"You've already emailed {o.to} about this.")
    if earlier := repository.company_already_contacted(conn, o):
        raise OutreachError(409, f"You've already emailed {o.company} about this, at {earlier.to}. Follow that one up instead.")
    cap = get_settings().max_sends_per_day
    if repository.sent_in_last_day(conn) >= cap:
        raise OutreachError(429, f"Scout sends at most {cap} emails a day (SCOUT_MAX_SENDS_PER_DAY). Try tomorrow.",
                            retry=True)
    contact = await contacts.check(o.to, o.to_source)
    if contact.status in ("invalid", "unknown"):  # held, not guessed at
        raise OutreachError(409, f"{contact.detail} Nothing was sent.", retry=contact.status == "unknown")
    attachments = await run_in_threadpool(_attachments, conn, o)
    if not repository.transition(conn, o.id, "approved", "sending", auto_retry=0):
        raise OutreachError(409, "This email is already being sent or was changed.")

    try:
        # Send exactly the approved version: replace any Gmail draft (which may have been edited in Gmail).
        if o.gmail_draft_id and not await run_in_threadpool(gmail.delete_draft, o.gmail_draft_id):
            raise gmail.DraftGone(o.gmail_draft_id)
        draft_id = await run_in_threadpool(
            lambda: gmail.create_draft(to=o.to, subject=o.subject, body=o.body, attachments=attachments))
        repository.update(conn, o.id, gmail_draft_id=draft_id)
        message_id = await run_in_threadpool(gmail.send_draft_checked, draft_id)
    except gmail.DraftGone:
        # Gmail can't say whether it was sent or deleted there, so don't risk sending twice.
        message = ("The Gmail draft for this email is gone: it was sent or deleted in Gmail. Check your Sent "
                   "folder; if it wasn't sent, send again and Scout will make a new draft.")
        repository.transition(conn, o.id, "sending", "approved", error=message, gmail_draft_id=None)
        raise OutreachError(409, message)
    except Exception as exc:
        repository.transition(conn, o.id, "sending", "approved", error=str(exc))
        raise _gmail_error(exc) from exc

    repository.transition(conn, o.id, "sending", "sent", gmail_message_id=message_id,
                          sent_at=repository.now(), error=None)
    audit.record(conn, o.profile_id, "Sent an email", f"To {o.to}: {o.subject} (approved by {o.approved_by})")
    return _get(conn, o.id)


# ---------- routes ----------

@router.post(
    "/profiles/{profile_id}/outreach", response_model=OutreachOut, status_code=201,
    summary="Research the company and draft a fact-checked cold email for a job or uploaded company",
)
async def create(profile_id: str, body: OutreachRequest, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    profile = confirmed_profile(conn, profile_id)
    try:
        target = load_target(conn, profile_id, body.job_id, body.company_id)
    except TargetNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    to, to_source, to_name = body.to, None, body.to_name
    if target.kind == "company" and not to:
        row = conn.execute("SELECT email, contact_name FROM companies WHERE id = ?", (target.company_id,)).fetchone()
        to, to_source, to_name = row["email"], "your list" if row["email"] else None, to_name or row["contact_name"]
    try:
        return await draft_outreach(conn, profile, target, to=to, to_source=to_source, to_name=to_name,
                                    company_url=body.company_url, attach_cv=body.attach_cv,
                                    tailored_cv_id=body.tailored_cv_id)
    except OutreachError as exc:
        raise _http(exc) from exc
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/profiles/{profile_id}/outreach", response_model=list[OutreachOut],
            summary="Cold emails for this profile, newest first; filter by status to see the review queue")
def list_for_profile(
    profile_id: str, status: Status | None = Query(None), conn: sqlite3.Connection = Depends(get_conn)
) -> list[OutreachOut]:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return repository.list_for_profile(conn, profile_id, status)


@router.get("/outreach/{outreach_id}", response_model=OutreachOut)
def get_one(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    return _get(conn, outreach_id)


def _forget_gmail_draft(draft_id: str | None) -> None:
    if not draft_id:
        return
    try:
        gmail.delete_draft(draft_id)
    except Exception as exc:  # not connected, network: the stale draft just stays in Gmail
        log.warning("Couldn't delete Gmail draft %s: %s", draft_id, exc)


@router.put("/outreach/{outreach_id}", response_model=OutreachOut,
            summary="Edit recipient, subject, body or attachments; an approved email goes back to draft")
async def edit(outreach_id: str, body: OutreachEdit, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    if o.status not in EDITABLE:
        raise HTTPException(409, f"This email is {o.status} and can't be edited.")
    fields: dict = {}
    if body.to is not None and body.to != o.to:
        if repository.is_blocked(conn, body.to):
            raise HTTPException(409, f"{body.to} is on your do-not-contact list.")
        contact = await contacts.check(body.to, "you")
        fields.update(to_email=body.to, to_source="you", contact=contact.model_dump_json())
        # Reasons about the old address no longer apply.
        o.report.hold_reasons = [h for h in o.report.hold_reasons if not h.startswith("No recipient:") and not (o.to and h.startswith(o.to))]
        if contact.status != "valid":
            o.report.hold_reasons.append(f"{body.to}: {contact.detail}")
    if body.subject is not None and body.subject != o.subject:
        fields["subject"] = body.subject
    if body.body is not None and body.body != o.body:
        fields["body"] = body.body

    report = o.report
    cv_id, letter_id, resume_id = o.tailored_cv_id, o.cover_letter_id, o.resume_id
    if body.attach_cv is False:
        cv_id = letter_id = None
    elif body.attach_cv and not cv_id:
        cv_id = repository.latest_tailored_cv(conn, o.profile_id, o.job_id, o.company_id)
        if not cv_id:
            raise HTTPException(400, "There's no tailored CV for this yet. Tailor one first.")
        resume_id = None
    if body.attach_resume is False:
        resume_id = None
    elif body.attach_resume and not resume_id:
        if not (resume := uploads.current(conn, o.profile_id, "resume")):
            raise HTTPException(400, "You haven't uploaded a resume yet. Add it under Pitch yourself first.")
        resume_id, cv_id = resume.id, None
    if body.attach_cover_letter is False:
        letter_id = None
    elif body.attach_cover_letter and not letter_id:
        letter_id = repository.latest_cover_letter(conn, o.profile_id, o.job_id, o.company_id)
        if not letter_id:
            raise HTTPException(400, "There's no cover letter for this yet. Write one first.")
    school_id = o.siwes_letter_id
    if body.attach_siwes_letter is False:
        school_id = None
    elif body.attach_siwes_letter and not school_id:
        if not (school_letter := uploads.current(conn, o.profile_id, "siwes")):
            raise HTTPException(400, "You haven't added your SIWES letter yet. Upload it in Settings first.")
        school_id = school_letter.id
    if school_id != o.siwes_letter_id:
        report.warnings = [w for w in report.warnings if not w.startswith("Your school's SIWES letter")]
    if (cv_id, letter_id, school_id, resume_id) != (o.tailored_cv_id, o.cover_letter_id, o.siwes_letter_id, o.resume_id):
        fields.update(tailored_cv_id=cv_id, cover_letter_id=letter_id, siwes_letter_id=school_id, resume_id=resume_id,
                      body=swap_attachment_line(fields.get("body", o.body), cv=bool(cv_id or resume_id), letter=bool(letter_id), siwes=bool(school_id),
                                                link=_resume_link(conn, o.profile_id)))
        target = _target_of(conn, o)
        cold = (cv_id or letter_id) and not uploads.current(conn, o.profile_id, "resume") and not _requested(target, fields.get("to_source", o.to_source))
        report.warnings = [w for w in report.warnings if w != COLD_ATTACHMENT_WARNING]
        if cold:
            report.warnings.append(COLD_ATTACHMENT_WARNING)
    if not fields:
        return o
    fields["report"] = report.model_dump_json()
    await run_in_threadpool(_forget_gmail_draft, o.gmail_draft_id)
    return repository.update(conn, outreach_id, **fields, status="draft", approved_at=None, approved_by=None,
                             gmail_draft_id=None)


@router.post("/outreach/{outreach_id}/approve", response_model=OutreachOut,
             summary="Mark this exact version as reviewed and ready to send (doesn't send it)")
def approve(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    if o.status == "approved":
        return o
    if o.status != "draft":
        raise HTTPException(409, f"This email is {o.status}.")
    problems = approval_problems(conn, o)
    if problems:
        raise HTTPException(400, " ".join(problems))
    if not repository.transition(conn, outreach_id, "draft", "approved", approved_at=repository.now(),
                                 approved_by="you"):
        raise HTTPException(409, "This email changed while you were approving it; review it again.")
    audit.record(conn, o.profile_id, "Approved an email", f"To {o.to}: {o.subject}")
    return _get(conn, outreach_id)


@router.post("/outreach/approve-batch", response_model=BatchResult,
             summary="Approve several emails you've read. Scout sends them one by one, spaced out, in business hours")
def approve_batch(body: BatchRequest, conn: sqlite3.Connection = Depends(get_conn)) -> BatchResult:
    if settings_store.get(conn).tier < 3:
        raise HTTPException(409, "Turn on batch approval in Settings first.")
    out = BatchResult(approved=0, problems={})
    for oid in dict.fromkeys(body.ids):
        o = repository.get(conn, oid)
        problems = ["Email not found."] if not o or who.owner_of(conn, o.profile_id) != who.me() else [f"This email is {o.status}."] if o.status != "draft" else approval_problems(conn, o)
        if not problems and not repository.transition(conn, oid, "draft", "approved", approved_at=repository.now(),
                                                      approved_by=repository.BATCH, auto_retry=1, error=None):
            problems = ["This email changed while you were approving it."]
        if problems:
            out.problems[oid] = " ".join(problems)
            continue
        out.approved += 1
        audit.record(conn, o.profile_id, "Approved an email", f"To {o.to}: {o.subject} (in a batch)")
    return out


@router.post("/outreach/{outreach_id}/sent-by-me", response_model=OutreachOut,
             summary="You sent this approved email yourself; record it so follow-ups and replies work")
def sent_by_me(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    if not repository.transition(conn, outreach_id, "approved", "sent", sent_at=repository.now(), error=None, auto_retry=0):
        raise HTTPException(409, "Approve this email first.")
    audit.record(conn, o.profile_id, "Recorded an email you sent", f"To {o.to}: {o.subject}")
    return _get(conn, outreach_id)


@router.post("/outreach/{outreach_id}/discard", response_model=OutreachOut, summary="Drop this email")
async def discard(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    if o.status not in EDITABLE:
        raise HTTPException(409, f"This email is {o.status}.")
    await run_in_threadpool(_forget_gmail_draft, o.gmail_draft_id)
    if not repository.transition(conn, outreach_id, o.status, "discarded", gmail_draft_id=None):
        raise HTTPException(409, "This email changed meanwhile; try again.")
    audit.record(conn, o.profile_id, "Discarded an email", o.subject)
    return _get(conn, outreach_id)


@router.post("/outreach/{outreach_id}/gmail-draft", response_model=OutreachOut,
             summary="Put the email in your Gmail Drafts to look at it there (doesn't send it)")
async def to_gmail_draft(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    if o.status not in EDITABLE:
        raise HTTPException(409, f"This email is {o.status}.")
    if not o.to:
        raise HTTPException(400, "Add a recipient first.")
    try:
        attachments = await run_in_threadpool(_attachments, conn, o)
        await run_in_threadpool(_forget_gmail_draft, o.gmail_draft_id)
        draft_id = await run_in_threadpool(
            lambda: gmail.create_draft(to=o.to, subject=o.subject, body=o.body, attachments=attachments))
    except OutreachError as exc:
        raise _http(exc) from exc
    except Exception as exc:
        raise _http(_gmail_error(exc)) from exc
    return repository.update(conn, outreach_id, gmail_draft_id=draft_id)


@router.post("/outreach/{outreach_id}/send", response_model=OutreachOut,
             summary="Send an approved email from your Gmail")
async def send(
    outreach_id: str,
    confirm: bool = Body(False, embed=True, description="Must be true: you've read the email and want it sent."),
    conn: sqlite3.Connection = Depends(get_conn),
) -> OutreachOut:
    o = _get(conn, outreach_id)
    if not confirm:
        raise HTTPException(400, 'Sending needs {"confirm": true}.')
    try:
        return await send_now(conn, o)
    except OutreachError as exc:
        raise _http(exc) from exc


# ---------- after sending ----------

async def _llm_call(work):
    try:
        return await work
    except after_sending.FollowUpError as exc:
        raise HTTPException(409, str(exc)) from exc
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/outreach/{outreach_id}/follow-up", response_model=OutreachOut, status_code=201,
             summary="Draft a follow-up: after 7 days without a reply, at most two; always waits for approval")
async def follow_up(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    o = _get(conn, outreach_id)
    profile = confirmed_profile(conn, o.profile_id)
    return await _llm_call(after_sending.follow_up(
        conn, o, profile, profiles.get_raw_text(conn, profile.id) or "", _target_of(conn, o)))


def _outcome(conn: sqlite3.Connection, o: OutreachOut, outcome: str) -> None:
    from app.tracker.service import set_outcome

    row = conn.execute("SELECT notes FROM tracker_outcomes WHERE profile_id = ? AND target = ?", (o.profile_id, o.target)).fetchone()
    set_outcome(conn, o.profile_id, o.target, outcome, row["notes"] if row else None)


@router.post("/outreach/{outreach_id}/reply", response_model=after_sending.ReplyOut,
             summary="Paste a reply you got: Scout says what it means and suggests an answer (never sent for you)")
async def reply(outreach_id: str, body: after_sending.ReplyRequest, conn: sqlite3.Connection = Depends(get_conn)) -> after_sending.ReplyOut:
    o = _get(conn, outreach_id)
    if o.status != "sent":
        raise HTTPException(409, "Only sent emails can have replies.")
    profile = confirmed_profile(conn, o.profile_id)
    out = await _llm_call(after_sending.read_reply(conn, o, profile, profiles.get_raw_text(conn, profile.id) or "", body.text))
    if out.label == "unsubscribe":
        repository.block(conn, o.to, repository.OPTED_OUT)
    if out.label != "out_of_office" and after_sending.outcome_of(conn, o) in (None, "applied", "no_response"):
        _outcome(conn, o, "rejected" if out.label in ("not_interested", "unsubscribe") else "replied")
    audit.record(conn, o.profile_id, "Recorded a reply", f"{o.company or o.to}: {out.label}")
    return out


@router.get("/outreach/{outreach_id}/history", summary="Earlier versions, follow-ups and replies for an email")
def history(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    o = _get(conn, outreach_id)
    return {"versions": repository.versions(conn, o.id), "replies": repository.replies(conn, o.id),
            "follow_ups": [{"id": f.id, "status": f.status, "sent_at": f.sent_at} for f in repository.follow_ups(conn, o.follow_up_of or o.id)],
            "follow_up_blocked": after_sending.why_not(conn, o)}


@router.post("/outreach/{outreach_id}/bounced", status_code=204,
             summary="This email bounced: never write to that address again, and pause sending until you've looked")
def bounced(outreach_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    o = _get(conn, outreach_id)
    if o.status != "sent":
        raise HTTPException(409, "Only sent emails can bounce.")
    repository.block(conn, o.to, "bounced")
    settings_store.put(conn, settings_store.get(conn).model_copy(
        update={"paused": True, "pause_reason": f"An email to {o.to} bounced. Check your other addresses before sending more."}))
    audit.record(conn, o.profile_id, "Recorded a bounce", f"{o.to}. Sending paused.")


# ---------- do-not-contact list ----------

@router.get("/do-not-contact", response_model=list[BlockedOut], summary="Addresses and domains Scout won't email")
def list_blocked(conn: sqlite3.Connection = Depends(get_conn)) -> list[BlockedOut]:
    return repository.blocked_list(conn)


@router.post("/do-not-contact", response_model=BlockedOut, status_code=201,
             summary="Never email this address (or '@domain') again, e.g. after a no, a removal request or a bounce")
def block(body: BlockRequest, conn: sqlite3.Connection = Depends(get_conn)) -> BlockedOut:
    return repository.block(conn, body.address, body.reason)


@router.delete("/do-not-contact/{address}", status_code=204, summary="Take an address off the list")
def unblock(address: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        found = repository.unblock(conn, address)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not found:
        raise HTTPException(404, "Not on the list.")
