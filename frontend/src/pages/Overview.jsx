import { useState } from "react";
import { go } from "../App.jsx";
import { day, plural } from "../api.js";
import { useScout } from "../context.js";
import SearchPanel from "../SearchPanel.jsx";
import { ButtonLink, External, Note, Page, StageBadge } from "../ui.jsx";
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
  const { profile, tracker, status, hasCv } = useScout();
  const [replacing, setReplacing] = useState(false);
  const cv = profile.profile;
  const due = tracker.rows.filter((r) => r.follow_up_due);
  const drafts = tracker.rows.filter((r) => r.email_status === "draft");
  const first = cv.full_name.split(" ")[0].toLowerCase().replace(/^./, (c) => c.toUpperCase());
  return (
    <Page title={`Hello, ${first}`} intro="Here's where your job search stands.">
      {status.backup_problem && <Note strong><strong>Backups aren't reaching Backblaze.</strong> {status.backup_problem} Scout keeps trying every half hour, and still keeps copies on its own computer.</Note>}
      {!hasCv && <Note><div className="section-head"><div><strong>You haven't added a CV yet.</strong> You can search and save jobs without one. Scout needs it to score jobs for you, tailor your CV and write emails.</div>
        <ButtonLink href="#/profile">Add your CV</ButtonLink></div></Note>}
      {hasCv && !profile.confirmed_at && (
        <Note strong><strong>Check what Scout read from your CV.</strong> Nothing is searched or written until you confirm it's right.
          <div className="row gap-top"><button type="button" className="primary" onClick={() => go("profile")}>Check my details</button></div></Note>
      )}
      {drafts.length > 0 && (
        <section className="panel">
          <div className="section-head"><h2>Waiting for you</h2><ButtonLink href="#/emails">All emails</ButtonLink></div>
          <ul className="plain-list">{drafts.slice(0, 4).map((r) => <li key={r.target}><span><strong>{r.company || "Unknown company"}</strong> {r.title} <span className="muted">{r.email_to || "Needs a recipient"}</span></span><ButtonLink primary href={`#/review/${r.outreach_id}`}>Review</ButtonLink></li>)}</ul>
        </section>
      )}
      {!status.gmail.connected && status.tier > 1 && tracker.rows.some((r) => r.email_status === "approved") && (
        <Note strong><strong>Gmail isn't connected,</strong> so approved emails can't go out.<div className="row gap-top"><ButtonLink primary href="/gmail/connect" target="_blank" rel="noreferrer">Connect Gmail</ButtonLink></div></Note>
      )}
      <section className="panel"><div className="section-head">
        <div><h2>Have someone's email address?</h2><p className="muted">You don't need a posting. Tell Scout who they are and it drafts the email.</p></div>
        <ButtonLink href="#/write">Email a company</ButtonLink></div></section>
      <SearchPanel key={profile.id + profile.updated_at} />
      <section className="panel">
        <div className="section-head">
          <div><h2>Your CV</h2><p className="muted">{!hasCv ? "Not added yet." : <>{cv.full_name}, added {day(profile.created_at)}. {plural(cv.skills.length, "skill")}, {plural(cv.experience.length, "role")}{profile.confirmed_at ? ". Confirmed." : ". Not confirmed yet."}</>}</p></div>
          <div className="row">
            <button type="button" onClick={() => go("profile")}>View and edit</button>
            <button type="button" aria-expanded={replacing} onClick={() => setReplacing(!replacing)}>{hasCv ? "Upload a new CV" : "Upload your CV"}</button>
          </div>
        </div>
        {replacing && <>{hasCv && <p className="muted">A new CV starts its own profile, with separate matches and applications. This one is kept.</p>}<UploadCv onDone={() => go("profile")} /></>}
      </section>
      {due.length > 0 && (
        <section>
          <h2>Ready to follow up</h2>
          <ul className="plain-list">{due.map((r) => <li key={r.target}><span><strong>{r.company}</strong> {r.title} <span className="muted">Emailed {day(r.sent_at)}, no reply recorded</span></span><ButtonLink href={`#/emails/${r.outreach_id}`}>Follow up</ButtonLink></li>)}</ul>
        </section>
      )}
      {tracker.rows.length > 0 && <>
        <dl className="figures">
          {GROUPS.map(([label, stages]) => <div key={label}><dt>{label}</dt><dd>{stages.reduce((n, s) => n + (tracker.counts[s] || 0), 0)}</dd></div>)}
        </dl>
        <section>
          <div className="section-head"><h2>Latest activity</h2><ButtonLink href="#/applications">All applications</ButtonLink></div>
          <ul className="plain-list">
            {tracker.rows.slice(0, 5).map((r) => <li key={r.target}><span><strong>{r.company || "Unknown company"}</strong> {r.title}</span><span className="row"><StageBadge row={r} /><External button href={r.url}>{r.kind === "job" ? "View job" : "Website"}</External></span></li>)}
          </ul>
        </section>
      </>}
    </Page>
  );
}
