# Scout

AI-powered job finder and applier. Scout reads your CV, finds roles that fit, tailors your CV to each role, and drafts cold emails tailored to each company. You review everything before it goes out.

## Status

| Stage | Status |
|---|---|
| 1. Profile: upload CV → structured profile + job preferences | ✅ Done |
| 2. Job discovery: Nigerian boards (MyJobMag, HotNigerianJobs) + company boards (Greenhouse / Lever / Ashby) | ✅ Done |
| 3. Matching: filters → keyword pre-filter → Gemini embeddings shortlist → Gemini scores with reasons and gaps | ✅ Done |
| 4. CV tailoring: rephrase/reorder only, every change fact-checked, DOCX export | ✅ Done |
| 5. Outreach (company research, tailored email, review queue, send) | Planned |

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # then fill it in
```

Gemini: create a key at https://aistudio.google.com/apikey and set `GEMINI_API_KEY` in `.env`.

## Run

```bash
uvicorn app.main:app --reload
```

Interactive API docs: http://127.0.0.1:8000/docs

Upload a CV (the file is the raw request body; PDF or DOCX, detected from its contents):

```bash
curl -X POST http://127.0.0.1:8000/profiles --data-binary @cv.pdf -H "Content-Type: application/pdf"
```

## API

| Method | Path | Does |
|---|---|---|
| POST | `/profiles` | Upload a CV; returns the extracted profile |
| GET | `/profiles/{id}` | Fetch a profile |
| PUT | `/profiles/{id}/profile` | Correct the extracted profile |
| PUT | `/profiles/{id}/preferences` | Set target roles, locations, remote, salary |
| POST | `/jobs/refresh` | Pull the latest jobs from every configured source |
| GET | `/jobs` | Search stored jobs (`q`, `location`, `remote`, `source`), newest first |
| GET | `/jobs/{id}` | One job |
| POST | `/profiles/{id}/matches` | Shortlist and score jobs for this profile (`shortlist`, `rescore`) |
| GET | `/profiles/{id}/matches` | Scored matches, best first (`min_score`) |
| POST | `/profiles/{id}/tailored-cvs` | Tailor the CV to a job (`job_id`) |
| GET | `/profiles/{id}/tailored-cvs` | Tailored CVs for this profile |
| GET | `/tailored-cvs/{id}` | One tailored CV with its fact-check report |
| GET | `/tailored-cvs/{id}/docx` | Download it as a Word document |
| POST | `/profiles/{id}/portfolio` | Read your GitHub and portfolio sites (from CV links, or `github_username` / `urls`) |
| PUT | `/profiles/{id}/portfolio` | Edit or remove portfolio items |
| GET | `/gmail/status` | Whether Gmail is connected |

## Layout

```
app/
  main.py         FastAPI app
  config.py       settings (.env), incl. the Gemini model
  db.py           SQLite
  llm.py          Gemini client + structured-output helper
  profile/        CV parsing, extraction, storage, routes
  jobs/           job sources (feeds + ATS APIs), storage, search, routes
  matching/       shortlist (filters, keywords, embeddings), Gemini scoring, routes
  tailoring/      CV tailoring, fact-checking, DOCX rendering, routes
  portfolio/      GitHub + website reading, project extraction, routes
  outreach/       Gmail access (drafts and sending)
tests/            pytest (Gemini is stubbed; no network needed)
```

## Gmail

Scout asks only for Gmail's *compose* permission: it can create drafts and send them, but can't read your mail.

1. Put the OAuth client file from Google Cloud Console at `secrets/gmail_client_secret.json` (git-ignored).
2. `python -m app.outreach.gmail auth` signs you in (opens a browser).
3. `python -m app.outreach.gmail test-draft` puts a test draft in your Drafts folder.

While the Google Cloud app is in *Testing* mode, Google expires the sign-in after 7 days; run step 2 again when Scout says so.

## Tests

```bash
pytest
```

## How matching works

1. **Filters:** remote roles must be open to your region (e.g. "Remote, Portugal" is dropped for someone in Lagos); on-site roles must be in a preferred location; job-board posts older than `SCOUT_MATCH_MAX_AGE_DAYS` are dropped.
2. **Keyword pre-filter (free):** keeps the 90 jobs sharing the most role/skill words with the profile, at most 15 per company.
3. **Embeddings:** Gemini embeds those jobs (cached, so only new or changed jobs are embedded again) and ranks them by similarity to the profile. Sized to stay inside the free tier; Scout waits and retries when Gemini says so.
4. **Scoring:** the top `shortlist` jobs (max 4 per company) go to Gemini in batches of 8. Each gets a 0-100 score, a verdict (strong 80+, possible 55-79, weak), reasons citing the CV, and gaps. Scores are reused until the profile or preferences change.

## How CV tailoring stays truthful

- Titles, companies, dates, education, certifications and languages are copied from your profile; the model never writes them. Every role stays, in its original order.
- Skills can only come from your own skill list (others are dropped and reported).
- Each rewritten bullet must cite the original bullet(s) it's based on and contain no numbers they don't.
- A second Gemini pass checks every bullet, the headline, the summary and project descriptions against your original CV. Anything that adds a fact, a tool, an outcome or inflated seniority is replaced with your original wording.
- Projects and technologies from your GitHub or portfolio site can be added; each is checked against the text it came from (README, repo details, site pages).
- The report lists every correction and why. If the fact-check itself fails, no CV is produced.

## Job sources

| Source | How | Notes |
|---|---|---|
| MyJobMag | Public aggregate RSS feed | Latest ~100 Nigerian jobs, structured fields |
| HotNigerianJobs | Public RSS feed | ~600 posts; one post can list several roles. Site signals reference-only use: we keep only the feed text and always link back |
| Greenhouse / Lever / Ashby | Public job-board APIs | `SCOUT_COMPANY_BOARDS`; default Moniepoint, LemFi, Canonical (hires remotely worldwide) |
| Jobberman | Not used | Its robots.txt disallows automated access to job pages and its API |

## Principles

- **Never invent experience.** The extracted CV text is stored as the source of truth; tailored CVs may only rephrase and reorder it.
- **A human approves every send.** Applications and emails go to a review queue first.
- **Use official job APIs**, not scraping of sites whose terms forbid it.
