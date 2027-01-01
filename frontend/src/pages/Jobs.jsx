import { useEffect, useState } from "react";
import { api, day, isWeb, plural } from "../api.js";
import { useScout } from "../context.js";
import AddJob from "../AddJob.jsx";
import SearchPanel, { wantsStudent } from "../SearchPanel.jsx";
import TargetActions from "../TargetActions.jsx";
import { Badge, ButtonLink, Downloads, Empty, External, FindCompany, Loading, Posting, Note, Page, StudentBadge, TaskButton } from "../ui.jsx";

const PAGE = 50;
const VERDICT = { strong: ["dark", "Strong"], possible: ["light", "Possible"], weak: ["outline", "Weak"] };

export default function Jobs() {
  const { profile } = useScout();
  return profile ? <YourJobs /> : <Browse />;
}

const SourceProblems = ({ sources = [] }) => {
  const failed = sources.filter((s) => s.error);
  return failed.length > 0 && <Note strong>Some sources couldn't be read: {failed.map((s) => `${s.source} (${s.error})`).join(", ")}</Note>;
};

// Without a CV there's nothing to match against, but anyone can look through the jobs.
function Browse() {
  const { refreshJobs, results, status } = useScout();
  const [view, setView] = useState("all");
  return (
    <Page title="Find jobs" intro="Browse everything Scout has collected.">
      <Note><div className="section-head"><div>Add your CV and Scout can score these for you, tailor your CV and draft emails.</div><ButtonLink href="#/profile">Add your CV</ButtonLink></div></Note>
      <SourceProblems sources={results.refresh?.sources} />
      <div className="tabs" role="group" aria-label="Which jobs">
        <button type="button" aria-pressed={view === "all"} onClick={() => setView("all")}>All jobs <span className="n">{status.jobs.stored}</span></button>
        <button type="button" aria-pressed={view === "student"} onClick={() => setView("student")}>SIWES and internships</button>
      </div>
      <div className="row"><TaskButton task="refresh-jobs" busyLabel="Getting jobs…" onClick={refreshJobs}>Check job boards for new jobs</TaskButton></div>
      {view === "student" ? <StudentJobs /> : <AllJobs />}
    </Page>
  );
}

function YourJobs() {
  const { refreshJobs, findMatches, results, status, profile, discovery } = useScout();
  const searching = discovery?.status === "running";
  const [view, setView] = useState(wantsStudent(profile.preferences.job_types) ? "student" : "matches");
  const m = results.match;
  return (
    <Page title="Find jobs">
      <SearchPanel key={profile.id + profile.updated_at} onTypes={(types, student) => { if (student) setView("student"); else if (!wantsStudent(types)) setView((v) => (v === "student" ? "matches" : v)); }} />
      <AddJob />
      <SourceProblems sources={results.refresh?.sources} />
      {m && (
        <Note strong={m.failed > 0}>
          {plural(m.eligible, "job")} passed your filters, and {m.shortlisted} made the shortlist.
          {m.failed > 0 && ` ${plural(m.failed, "job")} couldn't be scored: ${m.errors.join(" ") || "Gemini skipped them."} Run matching again to retry.`}
          {m.eligible === 0 && " Try adding locations or allowing remote work in your preferences."}
        </Note>
      )}
      <div className="tabs" role="group" aria-label="Which jobs">
        <button type="button" aria-pressed={view === "matches"} onClick={() => setView("matches")}>Your matches</button>
        <button type="button" aria-pressed={view === "student"} onClick={() => setView("student")}>SIWES and internships</button>
        <button type="button" aria-pressed={view === "all"} onClick={() => setView("all")}>All jobs <span className="n">{status.jobs.stored}</span></button>
      </div>
      <div className="row">
        <TaskButton task="refresh-jobs" busyLabel="Getting jobs…" disabled={searching} onClick={refreshJobs}>Only check job boards</TaskButton>
        <TaskButton task="find-matches" busyLabel="Matching…" disabled={!status.jobs.stored || !profile.confirmed_at || searching} onClick={findMatches}>Score stored jobs again</TaskButton>
      </div>
      {view === "matches" ? <Matches /> : view === "student" ? <StudentJobs /> : <AllJobs />}
    </Page>
  );
}

function Matches() {
  const { profileId, tracker, read } = useScout();
  const [matches, setMatches] = useState(null);
  const [min, setMin] = useState(55);
  useEffect(() => {
    let live = true;
    read(`/profiles/${profileId}/matches?limit=200&min_score=${min}`)
      .then((r) => { if (live && r) setMatches(r); });
    return () => { live = false; };
  }, [profileId, tracker, min, read]);
  if (!matches) return <Loading />;
  return (
    <>
      <label className="check"><input type="checkbox" checked={min === 0} onChange={(e) => setMin(e.target.checked ? 0 : 55)} /> Include weak matches</label>
      {!matches.length && <Empty title="No matches here yet">Search the job market above, and jobs that fit you will appear here.</Empty>}
      <ul className="cards">
        {matches.map((match) => (
          <JobCard key={match.job.id} job={match.job} score={match}>
            {match.best_role && match.best_role !== match.job.title && <p>Best fit: <strong>{match.best_role}</strong></p>}
            <div className="split">
              <div><h4>Why it fits</h4><ul>{match.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul></div>
              {match.gaps.length > 0 && <div><h4>Gaps</h4><ul>{match.gaps.map((g, i) => <li key={i}>{g}</li>)}</ul></div>}
            </div>
          </JobCard>
        ))}
      </ul>
    </>
  );
}

// Every SIWES and internship opening, whatever the role: the ones that fit you first, then the newest.
function StudentJobs() {
  const { profileId, tracker, read, busy, run, refresh } = useScout();
  const [jobs, setJobs] = useState(null);
  const [scores, setScores] = useState({});
  const [query, setQuery] = useState("");
  const [siwes, setSiwes] = useState(false);
  const load = () => Promise.all([read("/jobs?student=true&limit=200"), profileId && read(`/profiles/${profileId}/matches?limit=200`)]).then(([j, m]) => {
    if (m) setScores(Object.fromEntries(m.map((x) => [x.job.id, x])));
    if (j) setJobs(j);
  });
  useEffect(() => { load(); }, [profileId, tracker]);
  // The server looks for new ones at most once an hour, so opening this again is quick.
  useEffect(() => { run("internships", async () => { const r = await api("/jobs/internships/refresh", { method: "POST" }); if (r.new) await refresh(); }); }, []);
  if (!jobs) return <Loading />;
  const fit = (j) => (scores[j.id]?.score >= 55 ? scores[j.id].score : 0);
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = jobs.filter((j) => (!siwes || j.student === "siwes") && words.every((w) => `${j.title} ${j.company} ${j.location} ${j.description}`.toLowerCase().includes(w)))
    .sort((a, b) => fit(b) - fit(a));
  return (
    <>
      <div className="filters">
        <input type="search" aria-label="Search these openings" placeholder="Company, field or location" value={query} onChange={(e) => setQuery(e.target.value)} />
        <label className="check"><input type="checkbox" checked={siwes} onChange={(e) => setSiwes(e.target.checked)} /> Only ones that mention SIWES</label>
      </div>
      <p className="muted" role="status">{busy.internships && <span className="spinner" aria-hidden="true" />}{plural(shown.length, "opening")}, in any field.{busy.internships && " Looking for more…"}</p>
      <Note><div className="section-head"><div>Many companies take SIWES students without advertising. You can ask one directly.</div><ButtonLink href="#/write">Email a company</ButtonLink></div></Note>
      {!shown.length && !busy.internships && <Empty title="No openings found">Try a broader search.</Empty>}
      <ul className="cards">{shown.map((job) => <JobCard key={job.id} job={job} score={scores[job.id]} />)}</ul>
    </>
  );
}

function AllJobs() {
  const { status, run, read } = useScout();
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("");
  const [remote, setRemote] = useState(false);
  const [student, setStudent] = useState(false);
  const [jobs, setJobs] = useState(null);
  const [more, setMore] = useState(false);
  const url = (offset) => {
    const p = new URLSearchParams({ limit: PAGE, offset });
    if (query.trim()) p.set("q", query.trim());
    if (location.trim()) p.set("location", location.trim());
    if (remote) p.set("remote", "true");
    if (student) p.set("student", "true");
    return `/jobs?${p}`;
  };
  useEffect(() => {
    let live = true;
    const timer = setTimeout(async () => {
      const found = (await read(url(0))) || [];
      if (live) { setJobs(found); setMore(found.length === PAGE); }
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [query, location, remote, student, status.jobs.last_refreshed]);
  const loadMore = () => run("more-jobs", async () => {
    const next = await api(url(jobs.length));
    setJobs((now) => (now === jobs ? [...now, ...next] : now));
    setMore(next.length === PAGE);
  });
  return (
    <>
      <div className="filters">
        <input type="search" aria-label="Search jobs" placeholder="Title, company or keyword" value={query} onChange={(e) => setQuery(e.target.value)} />
        <input type="search" aria-label="Location" placeholder="Location" value={location} onChange={(e) => setLocation(e.target.value)} />
        <label className="check"><input type="checkbox" checked={remote} onChange={(e) => setRemote(e.target.checked)} /> Remote only</label>
        <label className="check"><input type="checkbox" checked={student} onChange={(e) => setStudent(e.target.checked)} /> Internships and SIWES</label>
      </div>
      {!jobs ? <Loading /> : !jobs.length ? <Empty title="No jobs found">{status.jobs.stored ? "Try a broader search." : "Use the button above to fetch some."}</Empty> : (
        <ul className="cards">{jobs.map((job) => <JobCard key={job.id} job={job} />)}</ul>
      )}
      {more && <TaskButton task="more-jobs" busyLabel="Loading…" onClick={loadMore}>Show more</TaskButton>}
    </>
  );
}

function JobCard({ job, score, children }) {
  const { tracker, profileId, run, refresh } = useScout();
  const target = `job-${job.id}`;
  const row = tracker?.rows.find((r) => r.target === target);
  const decide = (decision, done) => run(`decide-${job.id}`, async () => {
    await api(`/profiles/${profileId}/jobs/${job.id}/decision`, { method: "PUT", json: { decision } });
    await refresh();
  }, done);
  const facts = [{ "web search": "Found on the web", himalayas: "From Himalayas" }[job.source], job.location, job.remote && "Remote", job.employment_type, job.salary, job.posted_at && `Posted ${day(job.posted_at)}`].filter(Boolean);
  return (
    <li className="card">
      <div className="card-head">
        {score && <div className="score" aria-label={`Score ${score.score} out of 100`}>{score.score}</div>}
        <div className="grow">
          <h3>{isWeb(job.url) ? <External href={job.url}>{job.title}</External> : job.title}</h3>
          <p className="muted">{[job.company, ...facts].filter(Boolean).join(" · ")}</p>
          <p className="row links">{job.apply_email && <span>Apply by email: <a href={`mailto:${job.apply_email}`}>{job.apply_email}</a></span>}<FindCompany name={job.company} /></p>
        </div>
        <StudentBadge job={job} />
        {score && <Badge tone={VERDICT[score.verdict][0]}>{VERDICT[score.verdict][1]}</Badge>}
      </div>
      {children}
      {row?.tailored_cv_id && <div className="row"><strong>Your tailored CV</strong><ButtonLink href={`#/cv/${row.tailored_cv_id}`}>View</ButtonLink><Downloads kind="cv" id={row.tailored_cv_id} /></div>}
      {job.description && <details><summary>Job description</summary><Posting text={job.description} /></details>}
      <div className="card-foot">
        {profileId && <TargetActions target={target} row={row} quietEmail={!job.apply_email && isWeb(job.url)} />}
        <span className="row">
          {profileId && !row && <button type="button" onClick={() => decide("saved", "Saved to your applications.")}>Save</button>}
          {score && !row?.saved && <button type="button" onClick={() => decide("hidden", "Hidden.")}>Not for me</button>}
          <External primary={!job.apply_email} button href={job.url}>View and apply</External>
        </span>
      </div>
    </li>
  );
}
