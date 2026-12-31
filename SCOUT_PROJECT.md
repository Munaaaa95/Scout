# Scout: Project Requirements, Goals and System Reference

Version 0.1 (draft) | 30 December 2026

Scout is an AI agent that helps a job or internship seeker find fitting companies and roles, tailor their CV for each one without inventing anything, write a customized email or cover letter, and send it only after the user approves.

This file is the single reference for what Scout is, what it must do, how it is built, and what is still undecided. It covers Scout only. The healthcare outreach agent for Radiologyrc is a separate project with its own documents.

Conventions: **M** = must-have for the MVP, **S** = should-have (later version), **C** = could-have (later still). Text in [square brackets] is a decision or fact still to be confirmed.

---

## 1. Vision and goals

### 1.1 Vision

A job seeker gives Scout their details, CV, portfolio and a short account of their niche and journey. Scout finds places they would fit, researches each one, finds a suitable contact, tailors the CV, writes the message, and, if the user wants, sends it for them. Every claim in every document is traceable to something the user actually told Scout.

### 1.2 Goals

1. **Save time:** turn the repetitive work of searching, researching, tailoring and drafting into a short review-and-approve task.
2. **Improve fit:** each application targets a company and role the user plausibly fits, and speaks to that company's needs.
3. **Stay truthful:** zero invented skills, employers, titles, dates or numbers. This is the core promise and the main reason to trust Scout.
4. **Keep the user in control:** nothing is sent without the user's approval of that exact version.
5. **Protect the user's reputation and accounts:** low send volume, verified contacts, no spam behavior, no automation that breaks a platform's rules.
6. **Start small and prove value:** the first version produces a fact-checked tailored CV and email for one real job. Everything else is added after that works.

### 1.3 First user

The first user is the builder. Scout is built for the builder's own job and internship search first, including a request for a six-month SIWES placement (Nigeria's Students' Industrial Work Experience Scheme). Multi-user accounts, billing and public launch come later. [Confirm: personal use first, then productize.]

### 1.4 Non-goals (version 1)

- Automated LinkedIn messaging or scraping. LinkedIn restricts automation, so Scout can research and draft a note for the user to send by hand.
- Automated submission of forms on third-party job portals.
- Bulk or mass emailing.
- Making up or "improving" facts about the user.
- Negotiating salary or accepting offers on the user's behalf.
- Interview coaching, and job offers management.

### 1.5 Success measures

Targets to be set at kickoff and reviewed after the first real applications.

| Measure | Target |
|---|---|
| Fabricated claims found in reviewed outputs | 0 |
| Fact-check passes on the first attempt | [target] |
| Time from job posting to an approved draft | [target] |
| Applications sent per week, within safe limits | [target] |
| Bounce rate of sent emails | [threshold] |
| Reply rate and positive reply rate | Tracked, no target at first |

---

## 2. Users and scope

| User | Description |
|---|---|
| Job seeker (primary) | Student or professional applying for jobs or internships. Provides the profile and approves every output. |
| Builder / admin | Runs the system, manages keys, limits and safeguards. At first this is the same person. |
| Recipient | A hiring manager or recruiter who receives an email. Never logs in. Can ignore, reply or ask to stop. |

In scope: profile building, discovery, company research, contact finding and verification, CV tailoring, email and cover letter drafting, approval, Gmail drafts, capped sending, reply tracking and follow-ups, privacy controls, audit logs.

---

## 3. System overview

### 3.1 Pipeline

```
User input -> Profile -> Discovery -> Research -> Contact -> CV tailor
           -> Email writer -> Review gate -> Sender -> Tracker and follow-ups
```

### 3.2 Principles

1. **The AI decides, code enforces.** The model proposes. Caps, permissions, approvals and fact-checks are enforced in code, not by prompts.
2. **Humans approve what leaves the building.** Approval is tied to an exact version of a document.
3. **Untrusted content is data.** Web pages, job postings and replies never act as instructions.
4. **Everything is logged** so any output can be explained.
5. **Smallest loop first.** Add one capability at a time.

### 3.3 Agents

| Agent | Job | Output |
|---|---|---|
| Orchestrator | Runs the workflow, holds state, routes between agents, handles retries and pauses | Task plan |
| Profile Agent | Parses the CV and portfolio and interviews the user about their niche and journey | Master Profile |
| Discovery Agent | Finds and ranks companies and roles that fit | Ranked targets with sources |
| Research Agent | Reads company pages and the job posting | Company Brief with citations |
| Contact Agent | Finds a suitable person and a verified email | Contact record with confidence |
| CV Tailor Agent | Selects and rephrases real achievements for the role | Tailored CV |
| Email Agent | Writes the email or cover letter | Subject options, body, follow-ups |
| Sender Agent | Sends approved emails within limits | Send log |
| Tracker Agent | Detects replies and bounces, schedules follow-ups | Application status |

### 3.4 Decision boundaries

| The LLM decides | The runtime enforces in code | The human decides |
|---|---|---|
| Which tool to call next, search queries, company fit, which real achievements to emphasize, wording, when to ask the user | Input and output schemas, permissions, daily caps and spacing, duplicate blocking, do-not-contact list, fact-check gate, approval validity, bounce pause, kill switch | Whether the profile is true, the final CV and email text, what gets sent, the autonomy tier |

### 3.5 Autonomy tiers

| Tier | Mode | Behavior |
|---|---|---|
| T1 | Manual | Scout drafts. The user copies and sends. |
| T2 | Approve each | The user reviews and approves each email. Drafts appear in the user's Gmail. |
| T3 | Batch approve | The user approves a batch. Scout sends staggered over days within caps. |
| T4 | Full auto | Only for contacts above a confidence threshold, within a daily cap, opt-in. |

The first send to any new company always needs T2 or T3 approval, whatever the configured tier.

---

## 4. Context the system needs

### 4.1 Master Profile (built once, reused)

- **Identity:** name, phone, email, location, links (portfolio, GitHub, LinkedIn).
- **Niche and target roles**, and the user's own account of their journey.
- **Skills with proof:** tools, specialties, evidence.
- **Work history as atomic achievements.** Each achievement is a separate item with a stable ID such as `exp1-a2`. The tailor can choose and reorder them, and the fact-checker can point to the exact source of any claim.
- **Education, projects and certifications.**
- **Portfolio items:** title, description, URL, tags.
- **Voice samples** so emails sound like the user.
- **Preferences:** location or remote, job type (full-time, internship, SIWES, contract), company size, industries to avoid.
- **Constraints:** availability dates, work authorization, languages, institution's SIWES requirements.

The profile must be confirmed by the user before anything uses it.

### 4.2 Company Brief (per target)

Mission, values and tone, products and recent public activity, open roles and requirements, keywords the company uses, and a mapping from the user's real achievements to the company's needs. Each fact carries its source URL and is marked as sourced or inferred.

### 4.3 Job Posting

Title, company, URL, requirements, keywords, whether it accepts interns or SIWES students, and the raw text.

### 4.4 Contact Record

Name, title, business email, source URL, verification status, confidence score, date found.

### 4.5 Application State

Which CV version and email version went to which company, status, timestamps, replies, and follow-up schedule.

### 4.6 Memory layers

- **Short term:** the workflow checkpoint for the current run.
- **Long term:** the database for profile, leads, applications and history, plus vector search over the profile and job postings.
- **Learning:** outcomes (which angles and subject lines got replies) are stored for analytics. The MVP does not fine-tune models.

---

## 5. Functional requirements

### 5.1 Profile (PRF)

| ID | Requirement | Pri |
|---|---|---|
| PRF-1 | Upload a CV as PDF, DOCX or TXT and parse it into the Master Profile schema | M |
| PRF-2 | Assign stable IDs to every experience, achievement, education item and project in code | M |
| PRF-3 | Show the parsed profile and let the user correct it. Save a confirmed copy with a timestamp. | M |
| PRF-4 | Refuse to run downstream steps on an unconfirmed profile | M |
| PRF-5 | Clear error for scanned or unreadable PDFs | M |
| PRF-6 | Short interview that captures niche, journey, preferences and constraints | S |
| PRF-7 | Import portfolio items from links | S |
| PRF-8 | Store writing samples to capture the user's voice | S |
| PRF-9 | OCR for scanned CVs | C |

### 5.2 Job posting and research (RSR)

| ID | Requirement | Pri |
|---|---|---|
| RSR-1 | Accept a pasted job description and parse it into a JobPosting | M |
| RSR-2 | Accept a job posting URL and fetch it safely | S |
| RSR-3 | Build a Company Brief from public pages, with a source URL for every fact | S |
| RSR-4 | Mark each fact as sourced or inferred | S |
| RSR-5 | Detect whether the posting accepts interns or SIWES students | S |

### 5.3 Discovery (DSC)

| ID | Requirement | Pri |
|---|---|---|
| DSC-1 | Search for companies and roles from the profile, returning a source for every result | S |
| DSC-2 | Configurable sources: search API, job boards (for example Jobberman, MyJobMag, Indeed), company career pages, CSV, manual add | S |
| DSC-3 | Deduplicate results | S |
| DSC-4 | Score fit against the profile with a written rationale, and let the user override | S |
| DSC-5 | Filters: location, remote, job type, company size, excluded industries | S |
| DSC-6 | Saved searches and recurring discovery | C |

### 5.4 Contacts (CNT)

| ID | Requirement | Pri |
|---|---|---|
| CNT-1 | Find a suitable contact (recruiter, hiring manager, HR) from official pages or a contact data provider | S |
| CNT-2 | Prefer official careers or HR addresses over personal-looking ones | S |
| CNT-3 | Verify every email before it can be used. Statuses: valid, risky, invalid, unknown. | S |
| CNT-4 | Guessed addresses are flagged unverified and are never auto-sent | S |
| CNT-5 | Store the source and confidence for every contact | S |
| CNT-6 | Business contact details only | S |

### 5.5 CV tailoring (CVT)

| ID | Requirement | Pri |
|---|---|---|
| CVT-1 | Produce a tailored CV by selecting and ordering existing achievement IDs for a given job | M |
| CVT-2 | Light rephrasing is allowed. Adding skills, employers, titles, dates, tools or numbers that are not in the profile is not. | M |
| CVT-3 | Fact-check in two layers. Code checks that IDs exist and that every number, date, employer, tool and title appears in the cited source. A model check confirms each rephrased line means the same as its source. | M |
| CVT-4 | A failed fact-check blocks the CV and explains why | M |
| CVT-5 | Apply the CV writing rules in `backend/app/prompts/cv_rules.md` | M |
| CVT-6 | Render to DOCX and to a text-based PDF, single column, ATS-safe | M |
| CVT-7 | ATS keyword check against the job description, never adding unsupported keywords | S |
| CVT-8 | Keep every tailored version linked to the job it was made for | M |
| CVT-9 | Country-specific CV conventions (photo, age, referees) as a setting | S |

### 5.6 Email and cover letter (EML)

| ID | Requirement | Pri |
|---|---|---|
| EML-1 | Draft an email with two or three subject options, using only profile facts and sourced company facts | M |
| EML-2 | Draft a cover letter that names the exact role and company and cites real evidence | M |
| EML-3 | Apply the email rules in `backend/app/prompts/email_rules.md` | M |
| EML-4 | SIWES template: duration, dates, institution, course, and what the school provides (introduction letter, log book, ITF forms) | M |
| EML-5 | Follow-up drafts, at most two, with the timing from the rules | S |
| EML-6 | Show which profile facts each sentence relies on | S |
| EML-7 | Keep every draft version | M |

### 5.7 Approval (APR)

| ID | Requirement | Pri |
|---|---|---|
| APR-1 | Review screen showing the job, the tailored CV beside the master profile, the email, the contact and its source | S |
| APR-2 | Approval binds to the exact version. Any edit cancels it. | M |
| APR-3 | Autonomy tiers T1 to T4 with the first-send rule | S |
| APR-4 | Create approved emails as drafts in the user's Gmail | S |
| APR-5 | Record who approved what and when | M |

### 5.8 Sending (SND)

| ID | Requirement | Pri |
|---|---|---|
| SND-1 | Connect the user's Gmail by OAuth with the smallest scopes needed | S |
| SND-2 | Daily send cap and randomized spacing | S |
| SND-3 | Never email the same company or person twice about the same role | S |
| SND-4 | Do-not-contact list checked immediately before each send | S |
| SND-5 | Idempotent sends so a retry cannot create a duplicate | S |
| SND-6 | Auto-pause on bounces | S |
| SND-7 | Kill switch | S |
| SND-8 | Scheduling within the recipient's business hours | S |

### 5.9 Tracking (TRK)

| ID | Requirement | Pri |
|---|---|---|
| TRK-1 | Ingest replies and bounces and link them to the application | S |
| TRK-2 | Classify replies: interested, question, not now, wrong person, not interested, unsubscribe, out of office, other | S |
| TRK-3 | Stop follow-ups on any reply and on any request to stop | S |
| TRK-4 | Application status board and history | S |
| TRK-5 | Follow-up timers at 7 to 14 days, at most two | S |
| TRK-6 | Draft a suggested response to interested replies. Never auto-send it. | S |

### 5.10 Privacy and compliance (PRV)

| ID | Requirement | Pri |
|---|---|---|
| PRV-1 | Store only what is needed. Business contact data only for recipients. | M |
| PRV-2 | Record the source of every contact | S |
| PRV-3 | Let the user export and delete all their data | S |
| PRV-4 | Honor opt-outs permanently | S |
| PRV-5 | Follow the data protection rules that apply where Scout and its users are (for example Nigeria's NDPA, or GDPR for EU users). [Confirm with legal advice before public launch.] | S |
| PRV-6 | No credentials, ID numbers or account details in emails | M |
| PRV-7 | CV and profile files are stored privately and never committed to the repository | M |

### 5.11 Platform (PLT)

| ID | Requirement | Pri |
|---|---|---|
| PLT-1 | Command line interface for the MVP | M |
| PLT-2 | FastAPI service with upload endpoint | M |
| PLT-3 | Web interface: Profile, Matches, Review, Send | S |
| PLT-4 | Authentication and per-user data separation | S |
| PLT-5 | Audit log of every tool call, model call and send | S |
| PLT-6 | Spend limits for model and data-provider usage | S |

---

## 6. Agent behavior requirements

| ID | Requirement |
|---|---|
| AGT-1 | The agent loops: understand the goal, evaluate state, choose a tool or ask the user, read the result, re-plan. |
| AGT-2 | Every tool has a contract: input schema, output schema, timeout, permission scope and side-effect class (read, write-internal, external-send). |
| AGT-3 | The model can only request tools. The runtime validates and executes them. External-send tools run only after all pre-send checks pass. |
| AGT-4 | Prompt-injection defense. Job postings, web pages and replies are wrapped as untrusted data. Tool arguments derived from them are validated. The page fetcher blocks internal addresses and unsafe schemes. |
| AGT-5 | Structured outputs (JSON schema) for parsing, scoring, classification and fact-checking, with pinned prompt versions. |
| AGT-6 | Stop conditions: a maximum number of steps and spend per run, loop detection, escalation to the user after repeated failures. |
| AGT-7 | Model routing: a stronger model (`claude-sonnet-5-5`) for tailoring and writing, a smaller model (`claude-haiku-5-5`) for parsing and classification. [Check Anthropic's documentation for current model names.] |
| AGT-8 | Every run is traceable end to end. |
| AGT-9 | Prompts live in the repository as versioned files. A prompt or model change must pass the evaluation set before it merges. |

### 6.1 Tool catalog and build order

| Tool | Side effect | Phase |
|---|---|---|
| `parse_cv` | Read | 1 (built) |
| `tailor_cv` | Writes internal data | 1 |
| `fact_check` | Writes internal data, blocks on failure | 1 |
| `draft_email` | Writes internal data | 1 |
| `render_cv` | Creates a file | 1 |
| `search_companies`, `fetch_page` | Read | 2 |
| `research_company` | Writes internal data | 2 |
| `score_fit` | Writes internal data | 2 |
| `find_contact`, `verify_email` | Read | 3 |
| `create_gmail_draft` | Writes to the user's account (draft only) | 3 |
| `send_email` | External send. Runtime only, after approval. | 5 |
| `track_replies` | Read | 5 |

### 6.2 Fact-check specification

1. **Code layer:** every achievement ID exists. Every number, date, employer, title, tool and skill in the output appears in the cited source achievement or elsewhere in the profile.
2. **Model layer:** each rephrased line means the same as its source. Anything stronger, broader or more specific than the source fails.
3. **Decision:** any failure blocks the document. There is no override in the MVP. The user edits the profile or the draft and the check reruns.
4. **Evaluation:** a red-team set tries to push the tailor into adding a skill, title or number. The check must catch every one.

---

## 7. Non-functional requirements

Numeric values are targets to validate, not guarantees.

| ID | Area | Requirement |
|---|---|---|
| NFR-1 | Security | Secrets in environment variables or a secrets manager, never in code. `.env` is gitignored. OAuth tokens encrypted. |
| NFR-2 | Privacy | Data minimization. User files and parsed profiles never leave the user's own storage except to the model API call required to process them. |
| NFR-3 | Reliability | Retries with backoff. Sending fails closed: if a check or lookup is unavailable, the send is held. |
| NFR-4 | Performance | Tailoring and drafting for one job in under about 60 seconds. Longer jobs run in the background with visible progress. |
| NFR-5 | Cost control | Per-run and monthly spend limits. Use the smaller model wherever quality allows. Cache stable context. |
| NFR-6 | Observability | Structured logs, a trace per agent run, alerts on failed sends and spend limits. |
| NFR-7 | Usability | From a pasted job description to an approved draft with no developer help. Plain-language errors. |
| NFR-8 | Maintainability | Typed code, linting, tests on all enforcement logic, CI blocking failures. |
| NFR-9 | Portability | Containerized, no hard dependency on one cloud. |
| NFR-10 | Accessibility | Web interface aims for WCAG 2.1 AA. |

---

## 8. Writing standards (CV and email)

Scout follows rules built from university career-centre guidance, Purdue's email guidance and Google's published bullet framework. The prompt-ready rules are in `backend/app/prompts/cv_rules.md` and `backend/app/prompts/email_rules.md`. Sources and caveats are in `docs/SOURCES.md`.

Summary of the most important rules:

- Bullets start with an action verb and follow accomplished X, as measured by Y, by doing Z, but only with real numbers. No real number means no number.
- No first-person pronouns or "Responsible for" in bullets. Single-column, standard fonts, no tables or headers and footers, DOCX or text-based PDF.
- Cover letter at most one page, addressed to a named person where possible, tied to the job description.
- Email subjects are specific (about 5 to 8 words). Short paragraphs, one clear ask, a signature block.
- No attachment on a cold first contact unless the posting asked for one.
- First follow-up after 7 to 14 days, at most two in total, stop on any reply.
- Reply-rate statistics from vendor studies are directional only and are not hard rules.
- Country conventions (photo, age, referees) are a setting. No verified Nigerian-specific source was found, so ask the university career unit.

---

## 9. Technology

| Layer | Choice |
|---|---|
| Backend | Python, FastAPI, Pydantic |
| Model | Anthropic API (see AGT-7) |
| Orchestration | Plain functions through Phase 1. LangGraph from Phase 2, when the workflow has several steps and approval pauses. |
| Storage | JSON files in Phase 1, SQLite through Phase 3, PostgreSQL when deployed |
| Search and fetch | A search API (Tavily or Brave) and a page fetcher (Playwright or Firecrawl) |
| Contacts | A contact data provider (Hunter or Apollo) and an email verifier (ZeroBounce or NeverBounce). Check each provider's terms and pricing. |
| Email | Gmail API with the user's OAuth consent. Drafts first. |
| Frontend | Next.js and React |
| Observability | Langfuse for model traces, plus structured logs |
| Testing | pytest, golden CV and job-description sets, red-team cases |

---

## 10. Data model

| Entity | Key fields |
|---|---|
| Profile | Identity, links, headline, summary, skills, confirmed timestamp, version |
| Experience | ID (`exp1`), title, organization, dates as written, location, type |
| Achievement | ID (`exp1-a2`), text, skills, metrics as written |
| Education, Project, Certification | ID, fields as written |
| JobPosting | Title, company, URL, requirements, keywords, accepts interns, raw text |
| CompanyBrief | Facts with source URL and sourced or inferred flag |
| Contact | Name, title, email, source URL, verification, confidence |
| TailoredCV | Job reference, selected achievement IDs, rephrased text, fact-check result, files |
| EmailDraft | Job reference, subject options, body, version hash, facts used |
| Approval | Draft ID, version hash, approver, time |
| Send | Draft, mailbox, provider message ID, idempotency key, status |
| Reply | Send reference, label, confidence, received time |
| DoNotContact | Hashed email or domain, reason, source |
| AgentRun, ToolCall, AuditLog | Prompt version, model, inputs and outputs summary, cost, actor |

---

## 11. Repository and current status

Updated 31 December 2026. This section describes what exists. Where another section differs, this one is right.

### 11.1 Layout

`app/` is the FastAPI service, one folder per area (`profile`, `jobs`, `discovery`, `matching`, `tailoring`, `cover_letters`, `outreach`, `tracker`), `frontend/` is the React web app, and `tests/` holds the tests. Data is in SQLite under `data/`. The full layout and every endpoint are in `README.md`. The model is Gemini, called only from `app/llm.py`. Prompts sit beside the code that uses them.

### 11.2 Requirements met

All of PRF, RSR, DSC, EML, APR and SND. CNT except as below. CVT, TRK, PRV and PLT except as below.

### 11.3 Partly met or different

| ID | What differs |
|---|---|
| CNT-3 | Checks that the address's domain accepts email, not that the mailbox exists. That needs a paid verifier. |
| CVT-4 | A line that fails the fact-check is replaced by the user's own wording and reported. The CV is blocked only when the check can't run. |
| CVT-9 | Personal details and referees are settings. No photo, because CVT-6 rules out images. |
| APR-3 | In automatic mode, later emails to a company go out without approval. This departs from goal 4 in section 1.2, and the user has to choose it. |
| SND-8 | Business hours use this computer's clock and apply to automatic and batch sends, not to Send now. |
| TRK-1 | The user pastes replies and reports bounces. Reading them automatically needs permission to read the inbox. |
| PLT-6 | Limits are in tokens, not money. |

Daily search and queued sends run only while Scout is running.

### 11.4 Not built

- PLT-4 is done: accounts, with everything kept separate for each person (`app/accounts.py`). Email codes, invitations and owner-only Gemini caps too (`app/owner.py`). Left for a public launch: HTTPS hosting and billing.
- PRV-5: legal review before a public launch.
- NFR-1: encryption of the stored Gmail token. NFR-8: CI. NFR-9: a container.
- The evaluation set in sections 1.5 and 13.

---

## 12. Roadmap

Estimates are rough for one developer working steadily. Treat them as a guide and adjust after Phase 1.

| Phase | Goal | Estimate | Done when |
|---|---|---|---|
| 1. Core loop | A CV plus a pasted job description gives a fact-checked tailored CV and email | 2 weeks | One command produces both for a real job |
| 2. Discovery | Find and rank companies and roles, build Company Briefs | 2 to 3 weeks | A ranked, sourced shortlist with a brief for each |
| 3. Contacts and drafts | Find and verify contacts, create Gmail drafts | 2 weeks | Approved emails appear as drafts in Gmail with the CV attached |
| 4. Web interface | Profile, Matches, Review, Send | 2 to 3 weeks | Upload to approved drafts in the browser |
| 5. Sending and tracking | Capped sending, reply tracking, follow-ups | 2 to 3 weeks | Safe sends, replies detected, follow-ups stop on reply |
| 6. Hardening and launch | Accounts, privacy, tests, deployment | 2 weeks | Deployed and safe for other people |

### 12.1 Phase 1 steps, in order

1. Profile confirmation step.
2. `JobPosting` schema, with three real job descriptions saved as test files.
3. `tailor_cv` and its prompt.
4. `fact_check`, code layer first, then the model layer.
5. `draft_email` and cover letter.
6. `render_cv` to DOCX and PDF.
7. One command end to end: `python -m app.cli apply --job job.txt`.
8. Tests and an evaluation set of about 10 CV and job pairs plus red-team cases.

---

## 13. Testing and evaluation

- **Unit tests:** parsing, ID assignment, the code layer of the fact-check, writing-rule checks, all send limits.
- **Golden examples:** fixed CVs and job descriptions with expected behavior.
- **Red-team cases:** attempts to make the tailor invent skills, titles or numbers. All must be caught.
- **Injection tests:** malicious text in a job posting or reply must cause no tool call and no data leak.
- **End to end:** run on real jobs, and read the first 20 outputs by hand.
- **Rule linter:** automated checks from the CV and email rule files (action verbs, no pronouns, one page, subject length, one ask, no leftover placeholders).
- Rerun all of these whenever a prompt, model or schema changes.

---

## 14. Safeguards

- Fact-check gate and profile confirmation (Phase 1).
- Gmail drafts before any sending (Phase 3).
- Daily send cap, random spacing, duplicate protection, do-not-contact list, bounce auto-pause and kill switch (Phase 5).
- Prefer official careers addresses or verified emails. Guessed emails are never auto-sent.
- Send from the user's own account in small numbers. Never mass-send.
- Prompt-injection defenses on every external input.
- No automated LinkedIn messaging.
- No secrets, CVs or private data in the repository.

---

## 15. Risks

| Risk | Mitigation |
|---|---|
| The tailor adds something untrue | ID-based selection, two-layer fact-check, red-team tests |
| Wrong or guessed emails bounce | Verification, source tracking, unverified flag |
| Spam flags or a damaged email account | Drafts first, low caps, personalization, bounce auto-pause |
| Scraping breaks or violates a site's terms | Use APIs where possible, respect site rules, keep sources configurable |
| Scanned or badly formatted CVs fail to parse | Clear errors now, OCR later |
| Job listing is not open to interns or SIWES students | Detect it, and ask whether a placement is possible instead of assuming |
| Costs grow | Smaller model where possible, caching, spend limits |
| Scope grows too fast | Finish each phase's done-when test before starting the next |
| Name clash for "Scout" | Check domains, handles and trademarks before any public launch |

---

## 16. Open decisions

- Personal use first, then product: confirm.
- Search API, contact data provider and email verifier to use.
- Which job boards to support first.
- Storage move from JSON to SQLite and PostgreSQL: when.
- Country-specific CV conventions for Nigeria: ask the university career unit.
- Launch jurisdictions and legal review before public use.
- Name availability: domain, handles, trademark.
- Embedding model for matching, if vector search is used.

---

## 17. Glossary

| Term | Meaning |
|---|---|
| Master Profile | The confirmed, structured record of the user's facts. The only source Scout may draw on. |
| Achievement ID | A stable ID such as `exp1-a2` for one real achievement. |
| Company Brief | A sourced summary of a company built from public pages. |
| Fact-check | The two-layer check that every claim in an output traces to the profile. |
| ATS | Applicant tracking system, software employers use to screen applications. |
| SIWES | Students' Industrial Work Experience Scheme, Nigeria's industrial training programme for tertiary students. |
| Autonomy tier | How much human approval is needed before sending (T1 to T4). |
| Side-effect class | Whether a tool only reads, changes internal data, or contacts someone outside. |

---

## 18. Related documents

- Architecture and tool-flow PDFs for the job outreach agent.
- Scout Build Plan (document).
- `backend/app/prompts/cv_rules.md`, `backend/app/prompts/email_rules.md` and `docs/SOURCES.md`.
