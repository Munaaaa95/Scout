# Scout

AI-powered job finder and applier. Scout reads your CV, finds roles that fit, tailors your CV to each role, and drafts cold emails tailored to each company. You approve every email before it goes out, unless you choose automatic sending, and even then the first email to each company waits for you.

## Status

| Stage | Status |
|---|---|
| 1. Profile: upload CV → structured profile + job preferences | ✅ Done |
| 2. Job discovery: Nigerian boards (MyJobMag, HotNigerianJobs) + company boards (Greenhouse / Lever / Ashby) | ✅ Done |
| 3. Matching: filters → keyword pre-filter → Gemini embeddings shortlist → Gemini scores with reasons and gaps | ✅ Done |
| 4. CV tailoring: rephrase/reorder only, every change fact-checked, DOCX export | ✅ Done |
| 5. Outreach: company research, fact-checked cold email, review queue, send via Gmail | ✅ Done |
| 6. Cover letters, LaTeX-format CVs (PDF / LaTeX / DOCX, up to two pages) | ✅ Done |
| 7. Company lists (CSV / Excel), unsolicited job / internship / SIWES emails, auto-send | ✅ Done |
| 8. Application tracker dashboard | ✅ Done |
| 9. AI job-market search, adding jobs by link or text, follow-ups, reply help, pause switch, activity history, export and delete | ✅ Done |
| 10. Review screen, sending modes, address checks, fact ids and sources, Gemini usage limits, scanned CVs, daily search, command line | ✅ Done |

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # then fill it in
cd frontend                     # the web app (needs Node.js 22.12 or newer)
npm install
npm run build
cd ..
```

Gemini: create a key at https://aistudio.google.com/apikey and set `GEMINI_API_KEY` in `.env`.

## Run

```bash
uvicorn app.main:app --reload
```

Web app: http://localhost:8000/ (upload your CV, preferences, jobs and matches, applications, emails, company lists, settings). Run `npm run build` in `frontend/` again after changing it. To work on it with live reload, keep Scout running, run `npm run dev` in `frontend/` and open http://localhost:5173/. Until it's built, Scout only shows how to build it.

### The homepage

Visitors who aren't signed in see what Scout does, with links to sign in or create an account. Anyone can open it at `#/home`. It lives in `frontend/src/Home.jsx` and `home.css`; the people, companies and scores on it are made up.

### Accounts

Everyone signs up with a name, email and password, and sees only their own CVs, jobs they added, emails, lists, settings, limits, do-not-contact list and Gmail. Jobs from job boards are shared. The first account created on the computer Scout runs on takes over anything made before accounts existed.

- Every API route needs signing in unless it's in `PUBLIC` in `app/accounts.py`; ids in an address are checked against their owner there too.
- **The owner** is the first account made on the computer Scout runs on. Only they see **People and limits**: who may join (invite-only by default), blocking people, and Gemini caps nobody else can change (150,000 tokens per person per day by default). `python -m app.cli make-owner EMAIL` moves the role.
- **Email:** set the `SCOUT_SMTP_*` values in `.env`, restart, then use **Send me a test email** under People and limits. New people then confirm their email with a code, and forgotten passwords can be reset by email. Without it, accounts can only be created on Scout's own computer.
- Forgotten password without email: `python -m app.cli reset-password someone@example.com`.
- Everyone shares the `GEMINI_API_KEY` in `.env`. While the Google app is in Testing mode, add each person's Gmail address as a test user in Google Cloud Console before they connect it.

### Without a CV

New people get the whole site straight away. They can browse and save jobs, search the job market, add jobs, and fill in their preferences, pitch and SIWES details. Scoring, tailoring and writing ask for a CV when they're tried. The first CV uploaded (or details typed in) fills in the same profile, so nothing is lost.

### Backups

While Scout runs it copies the database once a day to `data/backups/` and keeps the newest seven. Gmail connections aren't in them.

They're on the same computer, so also send them to Backblaze B2 (the first 10 GB are free): make a **private** bucket and an application key with Read and Write access limited to that bucket, set `B2_KEY_ID` and `B2_APPLICATION_KEY` in `.env`, and restart Scout. Each day's backup is encrypted with `secrets/scout.key` before it's sent, and the newest 30 are kept. People and limits shows when the last one arrived, and Scout's owner is warned once a day is missed. **Keep a copy of `secrets/scout.key` somewhere else, such as a password manager. Without it the backups can't be opened.**

```bash
python -m app.cli backup                      # back up now
python -m app.cli restore                     # fetch the newest from Backblaze (--day 2027-01-31 for another)
```

`restore` never touches a database that's there: it puts the backup beside it and says what to do. On a new computer, set up Scout, put back `.env` and `secrets/scout.key`, then run it.

To restore one that's on this computer: stop Scout, move `data/scout.db`, `data/scout.db-wal` and `data/scout.db-shm` (if there) out of the way, copy a backup to `data/scout.db`, and start Scout. Copy a backup, not `scout.db` itself, while Scout is running.

### Hosting it

1. Serve it over HTTPS and set `SCOUT_PUBLIC_URL`. With a fresh database, also set `SCOUT_OWNER_EMAIL` to yours before signing up.
2. Set up email (above).
3. Set `GMAIL_REDIRECT_URI` to `https://your-address/gmail/oauth/callback` and add the same address to the OAuth client in Google Cloud Console.
4. Keep `data/` and `secrets/` on storage that survives restarts, back it up, and run one copy of Scout only (background work and sign-in limits live in that one process, so no `--workers`, and no `--reload`).
5. Behind a proxy, start uvicorn with `--forwarded-allow-ips` set to the proxy's address, so limits on wrong passwords count each visitor separately.

From the command line (same database, nothing is sent):

```bash
python -m app.cli parse cv.pdf            # read a CV and show what Scout understood
python -m app.cli confirm PROFILE_ID      # once it's right
python -m app.cli apply --job job.txt     # tailored CV, cover letter and email in data/applications
```

Interactive API docs: http://127.0.0.1:8000/docs

Sign in first and keep the cookie: `curl -c cookies.txt -X POST http://127.0.0.1:8000/auth/sign-in -H "Content-Type: application/json" -d '{"email": "...", "password": "..."}'`, then add `-b cookies.txt` to each request.

Upload a CV (the file is the raw request body; PDF, DOCX or plain text, detected from its contents):

```bash
curl -X POST http://127.0.0.1:8000/profiles --data-binary @cv.pdf -H "Content-Type: application/pdf"
```

## API

| Method | Path | Does |
|---|---|---|
| POST | `/profiles` | Upload a CV; returns the extracted profile |
| POST | `/profiles/start` | Your newest profile, or an empty one if you have none |
| GET | `/profiles/{id}` | Fetch a profile |
| PUT | `/profiles/{id}/profile` | Correct the extracted profile |
| POST | `/profiles/{id}/confirm` | Confirm the details are right. Matching and writing need this, and so does searching once there's a CV; editing the details clears it |
| PUT | `/profiles/{id}/preferences` | Set roles, locations, job types, salary, availability, your story and a writing sample |
| GET | `/profiles/{id}/export`, `/profiles/{id}/activity` | Download everything about a profile; see what Scout did |
| DELETE | `/profiles/{id}` | Delete a profile and everything made from it (the do-not-contact list is kept) |
| POST / GET | `/profiles/{id}/discovery` | Search the job market in the background; see progress and results |
| POST | `/profiles/{id}/jobs` | Add a job by link (`url`) or pasted `text` |
| PUT | `/profiles/{id}/jobs/{job_id}/decision` | `saved`, `hidden`, or null to undo |
| POST | `/jobs/refresh` | Pull the latest jobs from every configured source |
| GET | `/jobs` | Search stored jobs (`q`, `location`, `remote`, `source`), newest first |
| GET | `/jobs/{id}` | One job |
| POST | `/profiles/{id}/matches` | Shortlist and score jobs for this profile (`shortlist`, `rescore`) |
| GET | `/profiles/{id}/matches` | Scored matches, best first (`min_score`) |
| POST | `/profiles/{id}/tailored-cvs` | Tailor the CV to a job (`job_id`) |
| GET | `/profiles/{id}/tailored-cvs` | Tailored CVs for this profile |
| GET | `/tailored-cvs/{id}` | One tailored CV with its fact-check report |
| GET | `/tailored-cvs/{id}/{pdf,tex,docx}` | Download it: PDF and DOCX in the LaTeX layout, or the LaTeX source for Overleaf |
| POST | `/profiles/{id}/portfolio` | Read your GitHub and portfolio sites (from CV links, or `github_username` / `urls`) |
| PUT | `/profiles/{id}/portfolio` | Edit or remove portfolio items |
| GET | `/gmail/connect` | Open in a browser to connect Gmail |
| GET | `/gmail/status` | Whether Gmail is connected |
| POST | `/profiles/{id}/outreach` | Research the company and draft a cold email for a posted job (`job_id`) or an uploaded company (`company_id`); optional `to`, `to_name`, `attach_cv`, `tailored_cv_id`, `company_url`. Sent only if auto-send is on and it passes every check |
| POST | `/profiles/{id}/cover-letters` | Write a cover letter for a job (`job_id`) or uploaded company (`company_id`), optional `to_name` |
| GET | `/cover-letters/{id}`, `/cover-letters/{id}/{pdf,tex,docx}` | Read or download it (same layout as the CV) |
| PUT | `/cover-letters/{id}` | Edit its greeting, recipient or paragraphs |
| POST | `/profiles/{id}/company-lists` | Upload a CSV or .xlsx of companies (raw body; `purpose` = job / internship / siwes, optional `role`); each is researched and gets a drafted email |
| GET | `/profiles/{id}/company-lists`, `/company-lists/{id}` | Upload progress, company by company; `POST /company-lists/{id}/retry` retries failures |
| GET | `/profiles/{id}/tracker` | Every application and its stage |
| PUT | `/profiles/{id}/tracker/{job-12 or company-3}` | Record the outcome: applied, replied, interview, offer, rejected, no_response, withdrawn |
| GET / PUT | `/settings` | `tier` (1 manual, 2 approve each, 3 approve in batches, 4 automatic; `auto_send` is tier 4), `paused`, `daily_search`, `daily_token_limit`, `monthly_token_limit`; only the ones you give change |
| GET | `/usage` | Gemini tokens used, your limits, and the latest model, page and Gmail calls |
| POST | `/profiles/{id}/direct-emails` | Draft an email when an address is all you have: `to`, `company`, `role`, `purpose`, and optionally `hiring`, `asked_for_cv`, `details`, `to_name`, `website` |
| POST | `/outreach/approve-batch` | Approve several emails (`ids`); sent one by one. Needs tier 3 or 4 |
| POST | `/outreach/{id}/sent-by-me` | Record that you sent an approved email yourself |
| GET | `/cover-letters/{id}/versions` | Earlier wording |
| GET | `/status` | Gemini, Gmail, auto-send, sends today, jobs stored, review queue size |
| GET | `/profiles` | All profiles |
| GET | `/profiles/{id}/outreach` | Your emails, newest first (`status=draft` is the review queue) |
| GET | `/outreach/{id}` | One email with its research and fact-check report |
| PUT | `/outreach/{id}` | Edit `to`, `subject`, `body` or `attach_cv`; an approved email goes back to draft |
| POST | `/outreach/{id}/approve` | Mark it reviewed and ready (doesn't send) |
| POST | `/outreach/{id}/gmail-draft` | Put it in your Gmail Drafts to look at it there |
| POST | `/outreach/{id}/send` | Send an approved email (`{"confirm": true}`) |
| POST | `/outreach/{id}/discard` | Drop it |
| POST | `/outreach/{id}/follow-up` | Draft a follow-up to a sent email |
| POST | `/outreach/{id}/reply` | Paste a reply (`text`): what it means and a suggested answer, never sent for you |
| POST | `/outreach/{id}/bounced` | It bounced: block the address and pause all sending |
| GET | `/outreach/{id}/history` | Earlier versions, replies and follow-ups |
| GET / POST | `/do-not-contact` | List, or add an address or `@domain` Scout must never email (after a no, a removal request or a bounce) |
| DELETE | `/do-not-contact/{address}` | Take it off the list |

## Layout

```
app/
  main.py         FastAPI app
  config.py       settings (.env), incl. the Gemini model
  db.py           SQLite
  llm.py          Gemini client + structured-output helper
  profile/        CV parsing, extraction, storage, routes
  jobs/           job sources (feeds + ATS APIs), storage, search, routes
  discovery/      job-market search, adding single jobs, routes
  audit.py        activity history
  trace.py        log of model, page and Gmail calls, and usage limits
  cli.py          the command line
  matching/       shortlist (filters, keywords, embeddings), Gemini scoring, routes
  tailoring/      CV tailoring, fact-checking, DOCX rendering, routes
  portfolio/      GitHub + website reading, project extraction, routes
  outreach/       Gmail access, company research (website or Google search), email writer + fact-check, review queue, auto-send
  cover_letters/  cover-letter writer, fact-check, rendering
  companies/      CSV / Excel company lists, processed in the background
  tracker/        application stages, outcomes, status, settings, the dashboard route
  documents.py    the shared LaTeX résumé layout: .tex source, PDF, DOCX
  static/         dashboard.html (basic dashboard, shown until the web app is built)
  prompts/        Scout's writing rules (cv_rules.md, email_rules.md), given to Gemini and enforced in code
frontend/         the web app (React, Vite); Scout serves frontend/dist
docs/SOURCES.md   where each writing rule comes from, and how well it's verified
tests/            pytest (Gemini is stubbed; no network needed)
```

## Gmail

Scout asks only for Gmail's *compose* permission: it can create drafts and send them, but can't read your mail.

1. In Google Cloud Console enable the **Gmail API** for your project (APIs & Services → Library), then create an OAuth client of type **Web application** with the authorised redirect URI `http://localhost:8000/gmail/oauth/callback`, download its JSON, and save it as `secrets/gmail_client_secret.json` (git-ignored).
2. Start Scout and open http://localhost:8000/gmail/connect to sign in.
3. `python -m app.outreach.gmail test-draft` puts a test draft in your Drafts folder.

Saved Gmail sign-ins (`data/gmail_tokens/`) are encrypted with a key Scout makes in `secrets/scout.key` (`SCOUT_KEY_FILE` to keep it elsewhere). This protects a copy of `data/` that gets out, not a computer someone else controls. When moving Scout, move the key too, separately from `data/`; without it, everyone connects Gmail again.

While the Google Cloud app is in *Testing* mode, Google expires the sign-in after 7 days; run step 2 again when Scout says so.

## How cold emails work

1. **Who to write to.** An address printed in the job posting (hiring addresses like careers@ first; job-board, no-reply and do-not-contact addresses skipped), or one you give. Scout never guesses addresses. Give `to_name` (e.g. "Ms Okafor") to greet a person; otherwise it greets the company's team.
2. **Company research.** Scout reads the company website (`company_url`, or the recipient's domain unless it's webmail), but only pages its robots.txt allows: the home page and a few about/work pages. Gemini notes facts about the company; each must cite a page that was read and contain no numbers the page doesn't.
3. **Writing.** Scout writes the fixed parts: subject `Application: Role - Full Name`, greeting, attachment line, thanks, and signature (name, phone, email, LinkedIn/portfolio). Gemini writes only the opening (who you are, why you're writing, one true company detail), one or two proof paragraphs from your CV, and a single ask.
4. **Checks.** Contractions are expanded; paragraphs stay at four sentences or fewer; the exact role is always named; a second ask, attachment talk, placeholders, all-caps words, new numbers, and passwords or ID/account numbers are removed. Every remaining sentence goes through a second Gemini pass against your CV, the posting and the research; unsupported ones are removed. All removals are listed in the report, and an email over about 150 words gets a warning.
5. **Attachments.** Your tailored CV is attached only when the posting asks for a CV by email; otherwise the email offers to send it, since unexpected attachments from strangers look like spam. You can override with `attach_cv` (the attachment line follows).
6. **Unsolicited emails (companies with no posting).** The email says exactly what you're asking for, so one email is both the inquiry and the cold email: Scout writes the subject (`SIWES Internship Inquiry - Name, Course, Institution`, `Internship Inquiry: Area - Name`, `Job Inquiry: Role - Name`) and the ask, as a question about whether it's possible rather than assuming an opening. SIWES emails also state your level, the placement's duration and dates, and the documents your institution provides (set them under Settings in the dashboard, or `siwes` in preferences); if any are missing the email waits for you.
7. **Review, approve, send.** Emails start as `draft`. Edit if you like (your own edits aren't fact-checked), then `approve`, then `send` with `{"confirm": true}`. Approval is refused while the email has a placeholder, a password or ID/account number, no greeting, no recipient, or a blocked recipient. Any edit after approval returns it to draft, and sending always rebuilds the Gmail draft from the approved text, so edits made in Gmail aren't sent. Scout won't email the same company or address about the same role twice (unless the first bounced or reached the wrong person), never emails the do-not-contact list, and sends at most `SCOUT_MAX_SENDS_PER_DAY` (default 15) a day from your own account.

**Email a company** (in the menu): for when there's no posting. Give the address, company and role, and say whether they're hiring. If you don't know, the email asks and never claims a vacancy. If they asked for a CV, Scout tailors one and attaches it.

**Required details:** name, email, phone, a skill, at least one job or school, and start and end dates. Scout won't save or confirm a CV without them.

**SIWES and internships:** employers rarely name a position, so with either ticked, Scout gathers every opening it can find in any field (including MyJobMag's internships section) and lists them all under Find jobs, best fits first. Roles are optional.

**Pitch yourself:** a page for what your CV can't say: what you've built or run, results, pasted LinkedIn text and up to two posts, your resume as a file or a link, and a sample of your writing. All optional. With a resume uploaded, Scout tailors your CV to each job or company you email and attaches that; the uploaded file goes as it is only if tailoring fails.

**LaTeX:** tailored CVs and cover letters are written as LaTeX and downloadable as PDF, Word, or the LaTeX code itself (`.tex`, to edit in Overleaf). If this computer has Tectonic (on the PATH or at `tools/tectonic`), pdfLaTeX or XeLaTeX, the PDF is compiled from that source; otherwise Scout draws the same layout itself. Emails and cover letters draw on it with your CV and portfolio; tailored CVs use it for the headline, summary and what to put forward. Emails open with who you are, connect your work to something specific the company does, and are held for you if nothing specific is known about it.

**SIWES letter:** upload your school's introduction letter (PDF, Word, PNG or JPG) under SIWES details in Settings, and Scout attaches it to SIWES emails. It's stored in the local database and never sent to Gemini. Replacing or removing it sends unsent emails that carry it back for approval.

**Speed:** searching and scoring use the last model in `GEMINI_MODEL` (or `GEMINI_QUICK_MODEL`), and matches appear as they're scored. CVs, letters and emails still use the first model.

**Address checks:** before you approve, Scout looks up whether the address's domain accepts email and gives a confidence score based on where the address came from. A domain that can't receive email can't be approved. If the lookup fails, nothing is sent. This can't prove the mailbox exists; that needs a paid verifier.

**How emails go out** (Settings, or `tier`): *manual* (Scout only drafts), *approve each* (the default), *approve several at once* (sent one by one on weekdays from 9:00 to 17:00), or *automatic*.

**Automatic sending:** the first email to any company always waits for your approval. After that, emails to it that pass every check, at an address scoring 60 or more, are approved and sent as soon as they're drafted, marked `approved_by: auto-send`. Emails with no recipient, missing SIWES details, or an attachment the posting didn't ask for still wait in your review queue, and the daily cap and do-not-contact list still apply.

If auto-send can't send because the daily cap is reached or Gmail isn't connected, the email stays approved and Scout tries again every 10 minutes while it's running and auto-send is on. It re-checks each email first. Other failures, such as a network error partway through, wait for you, since the email may already have gone out.

**Interrupted sends:** if Scout stops while sending, the email goes back to approved at the next start with a note to check your Gmail Sent folder. Scout never resends these by itself.

**Do-not-contact list** (someone who asks not to be contacted can't be taken off it)**:** addresses, or whole domains written `@company.com`, that Scout must never email. Add someone when they say no, ask not to be contacted, or an email to them bounces. Drafts to them can't be approved or sent, and uploaded rows for them are skipped.

If you put an email in Gmail Drafts and then send or delete it in Gmail, Scout won't resend it: it asks you to check your Sent folder first. Scout can't read your inbox (compose permission only), so add bounces and "please stop" replies to the do-not-contact list yourself.

**Pausing:** Settings has a switch that stops every send at once. Reporting a bounce turns it on. Auto-send only sends on weekdays from 9:00 to 17:00 (this computer's time), 5 to 20 minutes apart.

**After sending:** paste a reply and Scout says what it means and suggests an answer to copy. Seven days after an email with no recorded outcome you can draft a follow-up, at most two, each adding a new fact and each needing your approval. A reply or any outcome other than "applied" stops them. A request to stop adds the address to the do-not-contact list.

**Addresses from the web:** if there's no address in the posting, Scout uses a hiring or general one printed on the company's own site at its own domain (never a named person's). Those emails, and ones to addresses found by web search, are never auto-sent.

## Searching the job market

"Search the job market" (Overview, Find jobs and Applications) uses your first three roles, your places and job types, and:

1. pulls the Nigerian job boards and company boards;
2. searches Himalayas for remote jobs open to people in Nigeria;
3. asks Gemini to search Google for openings, and for employers worth contacting. Only statements Google ties to a page count, and a result is dropped unless its company and title are in that statement. Openings whose page is gone are dropped too. Employers with no opening are listed as "Suggested by Scout"; nothing is drafted until you ask;
4. scores what it found.

Step 3 needs a Gemini key whose plan includes Google Search. Without it, Scout says so and the rest still runs. LinkedIn and Jobberman aren't searched, because they don't allow it; paste a posting from them under "Found a job yourself?".

## Company lists

Upload a CSV or Excel (.xlsx) sheet from the dashboard or `POST /profiles/{id}/company-lists`. Columns are matched by name: **Company** (required), **Email**, **Website**, **Contact name**, **Role or area**, **Purpose** (job / internship / SIWES; rows without one use the upload's `purpose`). Up to 100 companies per upload. Scout works through them one at a time in the background (picking up after a restart): it reads each company's website where robots.txt allows, otherwise looks the company up with Gemini's Google Search and keeps only statements Google ties to a source, then drafts the email.

## Cover letters

Written to the cover-letter section of the CV rules: "Dear Ms Okafor:" or "Dear Hiring Team:" (never "To whom it may concern"), the exact role and company, where the posting was found, one or two specific examples matched to the posting, your phone and email, thanks. The fact-checker also removes generic sentences that could sit in anyone's letter. One page; same layout and font as the CV. When a posting asks for a CV and cover letter by email, both are attached.

## Application tracker

Each posted job you matched (score 55+) or worked on, and each uploaded company, is an application. Its stage is the furthest of: found → matched → application started (CV tailored or cover letter written) → email drafted → email approved → email sent; or the outcome you record (applied, replied, interviewing, offer, rejected, no response, withdrawn; the last four count as finished).

## Tests

```bash
pytest
```

These use a pretend Gemini and run on GitHub on every push. To check that the real one doesn't invent things, see `evals/README.md`.

## How matching works

1. **Filters:** remote roles must be open to your region (e.g. "Remote, Portugal" is dropped for someone in Lagos); on-site roles must be in a preferred location; job-board posts older than `SCOUT_MATCH_MAX_AGE_DAYS` are dropped.
2. **Keyword pre-filter (free):** keeps the 90 jobs sharing the most role/skill words with the profile, at most 15 per company.
3. **Embeddings:** Gemini embeds those jobs (cached, so only new or changed jobs are embedded again) and ranks them by similarity to the profile. Sized to stay inside the free tier; Scout waits and retries when Gemini says so.
4. **Scoring:** the top `shortlist` jobs (max 4 per company) go to Gemini in batches of 8. Each gets a 0-100 score, a verdict (strong 80+, possible 55-79, weak), reasons citing the CV, and gaps. Scores are reused until the profile or preferences change.

## Writing rules

CVs and emails follow `app/prompts/cv_rules.md` and `app/prompts/email_rules.md` (sources and caveats in `docs/SOURCES.md`). Gemini gets each file in full; Scout enforces in code the checks that can be checked, and reports the ones it can't fix without changing your facts. Edit the files to change the rules.

## How CV tailoring stays truthful

- Titles, companies, dates, education, certifications and languages are copied from your profile; the model never writes them. Every role stays, in its original order.
- Skills can only come from your own skill list (others are dropped and reported).
- Each rewritten bullet must cite the original bullet(s) it's based on and contain no numbers they don't. Scout never estimates a metric: bullets without a measurable result are listed so you can add the real number to your profile.
- A second Gemini pass checks every bullet, the headline, the summary and project descriptions against your original CV. Anything that adds a fact, a tool, an outcome or inflated seniority is replaced with your original wording.
- CVs use the classic LaTeX résumé layout, up to two pages (checked on the rendered PDF), downloadable as PDF, LaTeX source (`.tex`, compiles on Overleaf) or DOCX. Emails attach PDF unless the posting asks for Word.
- Projects and technologies from your GitHub or portfolio site can be added; each is checked against the text it came from (README, repo details, site pages).
- CV rules enforced: a bullet that starts with "Responsible for", "Duties included" or "Helped with", uses "I/my/we", or has a placeholder is replaced with your original; 3 to 5 bullets per role (extras cut, unused originals added back); no end periods; sections ordered by importance for the job with standard headings; single column, named `Firstname_Lastname_CV.pdf` (or `.docx` / `.tex`).
- Warnings for what only you can fix: original bullets that break the style rules, mixed date formats, roles not newest-first, and a CV that runs past two pages.
- Every role, achievement, school and project has a stable id (`exp1-a2`). The tailored CV records which ones each line came from, and the web app shows them side by side.
- Personal details and referees appear only if you add them under "CV conventions". Photos aren't supported, because the CV rules forbid images.
- The report lists every correction and why. If the fact-check itself fails, no CV is produced.

## Job sources

| Source | How | Notes |
|---|---|---|
| MyJobMag | Public aggregate RSS feed | Latest ~100 Nigerian jobs, structured fields |
| HotNigerianJobs | Public RSS feed | ~600 posts; one post can list several roles. Site signals reference-only use: we keep only the feed text and always link back |
| Greenhouse / Lever / Ashby | Public job-board APIs | `SCOUT_COMPANY_BOARDS`; default Moniepoint, LemFi, Canonical (hires remotely worldwide) |
| Himalayas | Public search API | Remote jobs open to Nigeria. Its terms require linking to its own page and naming it as the source |
| Google Search | Through Gemini | Needs a plan that includes it |
| Jobberman | Not used | Its robots.txt disallows automated access to job pages and its API |

## Principles

- **Never invent experience.** The extracted CV text is stored as the source of truth; tailored CVs may only rephrase and reorder it.
- **You control what gets sent.** By default every email waits in the review queue for your approval. Auto-send is off until you turn it on; it then sends only emails that pass every check, and leaves the rest for you.
- **Use official job APIs**, not scraping of sites whose terms forbid it.
