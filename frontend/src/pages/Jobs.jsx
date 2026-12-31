import { useEffect, useState } from "react";
import { api, day, plural } from "../api.js";
import { useScout } from "../context.js";
import AddJob from "../AddJob.jsx";
import SearchPanel from "../SearchPanel.jsx";
import TargetActions from "../TargetActions.jsx";
import { Badge, Empty, External, Loading, Note, Page, StudentBadge, TaskButton } from "../ui.jsx";

const PAGE = 50;
const VERDICT = { strong: ["dark", "Strong"], possible: ["light", "Possible"], weak: ["outline", "Weak"] };

export default function Jobs() {
  const { refreshJobs, findMatches, results, status, profile, discovery } = useScout();
  const searching = discovery?.status === "running";
  const [view, setView] = useState("matches");
  const failed = results.refresh?.sources.filter((s) => s.error) || [];
  const m = results.match;
  return (
    <Page title="Find jobs">
      <SearchPanel key={profile.id + profile.updated_at} />
      <AddJob />
      {failed.length > 0 && <Note strong>Some sources couldn't be read: {failed.map((s) => `${s.source} (${s.error})`).join(", ")}</Note>}
      {m && (
        <Note strong={m.failed > 0}>
          {plural(m.eligible, "job")} passed your filters, and {m.shortlisted} made the shortlist.
          {m.failed > 0 && ` ${plural(m.failed, "job")} couldn't be scored: ${m.errors.join(" ") || "Gemini skipped them."} Run matching again to retry.`}
          {m.eligible === 0 && " Try adding locations or allowing remote work in your preferences."}
        </Note>
      )}
      <div className="tabs" role="group" aria-label="Which jobs">
        <button type="button" aria-pressed={view === "matches"} onClick={() => setView("matches")}>Your matches</button>
        <button type="button" aria-pressed={view === "all"} onClick={() => setView("all")}>All jobs <span className="n">{status.jobs.stored}</span></button>
      </div>
      <div className="row">
        <TaskButton task="refresh-jobs" busyLabel="Getting jobs…" disabled={searching} onClick={refreshJobs}>Only check job boards</TaskButton>
        <TaskButton task="find-matches" busyLabel="Matching…" disabled={!status.jobs.stored || !profile.confirmed_at || searching} onClick={findMatches}>Score stored jobs again</TaskButton>
      </div>
      {view === "matches" ? <Matches /> : <AllJobs />}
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

function AllJobs() {
  const { status, run, read } = useScout();
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("");
  const [remote, setRemote] = useState(false);
  const [jobs, setJobs] = useState(null);
  const [more, setMore] = useState(false);
  const url = (offset) => {
    const p = new URLSearchParams({ limit: PAGE, offset });
    if (query.trim()) p.set("q", query.trim());
    if (location.trim()) p.set("location", location.trim());
    if (remote) p.set("remote", "true");
    return `/jobs?${p}`;
  };
  useEffect(() => {
    let live = true;
    const timer = setTimeout(async () => {
      const found = (await read(url(0))) || [];
      if (live) { setJobs(found); setMore(found.length === PAGE); }
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [query, location, remote, status.jobs.last_refreshed]);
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
      </div>
      {!jobs ? <Loading /> : !jobs.length ? <Empty title="No jobs found">{status.jobs.stored ? "Try a broader search." : "Search the job market above to fetch some."}</Empty> : (
        <ul className="cards">{jobs.map((job) => <JobCard key={job.id} job={job} />)}</ul>
      )}
      {more && <TaskButton task="more-jobs" busyLabel="Loading…" onClick={loadMore}>Show more</TaskButton>}
    </>
  );
}

function JobCard({ job, score, children }) {
  const { tracker, profileId, run, refresh } = useScout();
  const target = `job-${job.id}`;
  const row = tracker.rows.find((r) => r.target === target);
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
          <h3>{job.title}</h3>
          <p className="muted">{[job.company, ...facts].filter(Boolean).join(" · ")}</p>
        </div>
        <StudentBadge job={job} />
        {score && <Badge tone={VERDICT[score.verdict][0]}>{VERDICT[score.verdict][1]}</Badge>}
      </div>
      {children}
      {job.description && <details><summary>Job description</summary><p className="prose">{job.description}</p></details>}
      <div className="card-foot">
        <TargetActions target={target} row={row} />
        <span className="row">
          {!row && <button type="button" className="quiet" onClick={() => decide("saved", "Saved to your applications.")}>Save</button>}
          {score && !row?.saved && <button type="button" className="quiet" onClick={() => decide("hidden", "Hidden.")}>Not for me</button>}
          <External href={job.url}>Open posting</External>
        </span>
      </div>
    </li>
  );
}
