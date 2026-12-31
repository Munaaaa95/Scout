import { useState } from "react";
import { go } from "../App.jsx";
import { day, plural } from "../api.js";
import { useScout } from "../context.js";
import SearchPanel from "../SearchPanel.jsx";
import { Note, Page, StageBadge } from "../ui.jsx";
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
  const { profile, tracker } = useScout();
  const [replacing, setReplacing] = useState(false);
  if (!profile) return <Welcome />;
  const cv = profile.profile;
  const due = tracker.rows.filter((r) => r.follow_up_due);
  const first = cv.full_name.split(" ")[0].toLowerCase().replace(/^./, (c) => c.toUpperCase());
  return (
    <Page title={`Hello, ${first}`} intro="Here's where your job search stands.">
      {!profile.confirmed_at && (
        <Note strong><strong>Check what Scout read from your CV.</strong> Nothing is searched or written until you confirm it's right.
          <div className="row gap-top"><button type="button" className="primary" onClick={() => go("profile")}>Check my details</button></div></Note>
      )}
      <SearchPanel key={profile.id + profile.updated_at} />
      <section className="panel">
        <div className="section-head">
          <div><h2>Your CV</h2><p className="muted">{cv.full_name}, added {day(profile.created_at)}. {plural(cv.skills.length, "skill")}, {plural(cv.experience.length, "role")}{profile.confirmed_at ? ". Confirmed." : ". Not confirmed yet."}</p></div>
          <div className="row">
            <button type="button" onClick={() => go("profile")}>View and edit</button>
            <button type="button" aria-expanded={replacing} onClick={() => setReplacing(!replacing)}>Upload a new CV</button>
          </div>
        </div>
        {replacing && <><p className="muted">A new CV starts its own profile, with separate matches and applications. This one is kept.</p><UploadCv onDone={() => go("profile")} /></>}
      </section>
      {due.length > 0 && (
        <section>
          <h2>Ready to follow up</h2>
          <ul className="plain-list">{due.map((r) => <li key={r.target}><span><strong>{r.company}</strong> {r.title} <span className="muted">Emailed {day(r.sent_at)}, no reply recorded</span></span><a href={`#/emails/${r.outreach_id}`}>Follow up</a></li>)}</ul>
        </section>
      )}
      {tracker.rows.length > 0 && <>
        <dl className="figures">
          {GROUPS.map(([label, stages]) => <div key={label}><dt>{label}</dt><dd>{stages.reduce((n, s) => n + (tracker.counts[s] || 0), 0)}</dd></div>)}
        </dl>
        <section>
          <div className="section-head"><h2>Latest activity</h2><a href="#/applications">All applications</a></div>
          <ul className="plain-list">
            {tracker.rows.slice(0, 5).map((r) => <li key={r.target}><span><strong>{r.company || "Unknown company"}</strong> {r.title}</span><StageBadge row={r} /></li>)}
          </ul>
        </section>
      </>}
    </Page>
  );
}

function Welcome() {
  return (
    <Page title="Start with your CV" intro="Scout reads it once, then uses it to find jobs, tailor your CV and write to employers.">
      <UploadCv onDone={() => go("profile")} />
      <ol className="how">
        <li><strong>Check your details</strong><span>Correct anything Scout misread. It only ever uses facts you've confirmed.</span></li>
        <li><strong>Let Scout search</strong><span>It looks through job boards and the web, then scores what it finds.</span></li>
        <li><strong>Approve what goes out</strong><span>Read and edit each tailored CV, letter and email before sending.</span></li>
      </ol>
    </Page>
  );
}
