import { go } from "../App.jsx";
import { when } from "../api.js";
import { useScout } from "../context.js";
import { Page, StageBadge, TaskButton } from "../ui.jsx";
import UploadCv from "../UploadCv.jsx";

const GROUPS = [
  ["To work on", ["found", "matched", "started"]],
  ["Email to review", ["email_drafted"]],
  ["Approved", ["email_approved"]],
  ["Sent or applied", ["email_sent", "applied"]],
  ["Replies and interviews", ["replied", "interview"]],
  ["Finished", ["offer", "rejected", "no_response", "withdrawn"]],
];

export default function Overview() {
  const { status, profile, tracker, refreshJobs, findMatches, results } = useScout();
  const prefs = profile?.preferences;
  const matched = Boolean(tracker?.rows.some((r) => r.match_score != null) || results.match);
  const steps = [
    { title: "Add your CV", done: Boolean(profile), text: profile ? `Using ${profile.profile.full_name}'s CV.` : "Scout reads it once and builds everything from it.",
      action: profile ? <button type="button" onClick={() => go("profile")}>Check details</button> : <UploadCv onDone={() => go("profile")} /> },
    { title: "Say what you want", done: Boolean(prefs?.target_roles.length), text: prefs?.target_roles.length ? prefs.target_roles.join(", ") : "The roles and places you're interested in.",
      action: <button type="button" disabled={!profile} onClick={() => go("profile/preferences")}>{prefs?.target_roles.length ? "Change" : "Set preferences"}</button> },
    { title: "Get the latest jobs", done: status.jobs.stored > 0, text: status.jobs.stored ? `${status.jobs.stored} stored. Updated ${when(status.jobs.last_refreshed)}.` : "From Nigerian job boards and company career pages.",
      action: <TaskButton task="refresh-jobs" busyLabel="Getting jobs…" onClick={refreshJobs}>{status.jobs.stored ? "Get new jobs" : "Get jobs"}</TaskButton> },
    { title: "Find your matches", done: matched, text: "Gemini scores the best fits. This can take a few minutes.",
      action: <TaskButton task="find-matches" busyLabel="Matching…" disabled={!profile || !status.jobs.stored}
        onClick={async () => { if (await findMatches()) go("jobs"); }}>{matched ? "Match again" : "Find matches"}</TaskButton> },
  ];
  const next = steps.findIndex((s) => !s.done);
  const recent = tracker?.rows.slice(0, 5) || [];
  return (
    <Page title={profile ? `Hello, ${profile.profile.full_name.split(" ")[0]}` : "Welcome to Scout"}
      intro={next >= 0 ? "Finish these steps to see jobs that fit you." : "Here's where your job search stands."}>
      {tracker?.rows.length > 0 && (
        <dl className="figures">
          {GROUPS.map(([label, stages]) => (
            <div key={label}><dt>{label}</dt><dd>{stages.reduce((n, s) => n + (tracker.counts[s] || 0), 0)}</dd></div>
          ))}
        </dl>
      )}
      <ol className="steps">
        {steps.map((s, i) => (
          <li key={s.title} className={s.done ? "done" : i === next ? "next" : ""}>
            <span className="mark" aria-hidden="true">{s.done ? "✓" : i + 1}</span>
            <div><h2>{s.title}{s.done && <span className="sr"> (done)</span>}</h2><p className="muted">{s.text}</p></div>
            {s.action}
          </li>
        ))}
      </ol>
      {recent.length > 0 && (
        <section>
          <div className="section-head"><h2>Latest activity</h2><a href="#/applications">All applications</a></div>
          <ul className="plain-list">
            {recent.map((r) => (
              <li key={r.target}><span><strong>{r.company || "Unknown company"}</strong> {r.title}</span><StageBadge row={r} /></li>
            ))}
          </ul>
        </section>
      )}
    </Page>
  );
}
