import { useState } from "react";
import { api, OUTCOMES, PURPOSE, when } from "../api.js";
import { useScout } from "../context.js";
import AddJob from "../AddJob.jsx";
import SearchPanel from "../SearchPanel.jsx";
import TargetActions from "../TargetActions.jsx";
import { Badge, ButtonLink, Downloads, Empty, External, FindCompany, Page, StageBadge } from "../ui.jsx";

export default function Applications() {
  const { tracker, profile } = useScout();
  const [query, setQuery] = useState("");
  const [stage, setStage] = useState("");
  const [hide, setHide] = useState(false);
  const stages = [...new Map(tracker.rows.map((r) => [r.stage, r.stage_label]))];
  const picked = stages.some(([key]) => key === stage) ? stage : "";
  const rows = tracker.rows.filter((r) =>
    `${r.company} ${r.title}`.toLowerCase().includes(query.toLowerCase()) && (!picked || r.stage === picked) && !(hide && r.finished));
  return (
    <Page title="Applications" intro="Every job and company you're working on, and what happened.">
      <SearchPanel key={profile.id + profile.updated_at} />
      <AddJob />
      <div className="filters">
        <input type="search" aria-label="Search applications" placeholder="Company or role" value={query} onChange={(e) => setQuery(e.target.value)} />
        <select aria-label="Stage" value={picked} onChange={(e) => setStage(e.target.value)}>
          <option value="">All stages</option>
          {stages.map(([key, label]) => <option key={key} value={key}>{label} ({tracker.counts[key]})</option>)}
        </select>
        <label className="check"><input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} /> Hide finished</label>
      </div>
      {!rows.length && (tracker.rows.length
        ? <Empty title="Nothing matches those filters" />
        : <Empty title="No applications yet">Search the job market above, add a job yourself, <a href="#/write">email a company</a>, or <a href="#/companies">upload a list of companies</a>.</Empty>)}
      <ul className="cards">{rows.map((r) => <Row key={r.target} row={r} />)}</ul>
    </Page>
  );
}

function Row({ row }) {
  const { profileId, run, refresh } = useScout();
  const [notes, setNotes] = useState(row.notes || "");
  const save = (changes) => run(`track-${row.target}`, async () => {
    await api(`/profiles/${profileId}/tracker/${row.target}`, { method: "PUT", json: { outcome: row.outcome, notes: notes.trim() || null, ...changes } });
    await refresh();
  }, "Saved.");
  const what = row.kind === "job" ? row.title : [PURPOSE[row.purpose], row.title].filter(Boolean).join(" · ");
  const id = `outcome-${row.target}`;
  return (
    <li className="card">
      <div className="card-head">
        <div className="grow">
          <h3>{row.company || "Unknown company"}</h3>
          <p className="muted">{[what, row.match_score != null && `Match ${row.match_score}`, `Updated ${when(row.updated_at)}`].filter(Boolean).join(" · ")}</p>
        </div>
        <StageBadge row={row} />
      </div>
      {row.kind === "job" || !row.url ? <p><FindCompany name={row.company} /></p> : null}
      {row.list_status === "working" && <p className="muted"><span className="spinner" />Researching this company…</p>}
      {row.list_status === "suggested" && <p><Badge>Suggested by Scout</Badge> {row.list_error}</p>}
      {((row.list_status !== "suggested" && row.list_error) || row.email_error) && <p className="problem">{row.email_error || row.list_error}</p>}
      {row.follow_up_due && <div><ButtonLink href={`#/emails/${row.outreach_id}`}>Follow up</ButtonLink></div>}
      <dl className="facts">
        {row.tailored_cv_id && <div><dt>Tailored CV</dt><dd className="row"><a className="button small" href={`#/cv/${row.tailored_cv_id}`}>View</a><Downloads kind="cv" id={row.tailored_cv_id} /></dd></div>}
        {row.cover_letter_id && <div><dt>Cover letter</dt><dd className="row"><a className="button small" href={`#/letter/${row.cover_letter_id}`}>View and edit</a><Downloads kind="letter" id={row.cover_letter_id} /></dd></div>}
        {row.outreach_id && row.email_status !== "discarded" && (
          <div><dt>Email</dt><dd>{row.email_to || "No recipient yet"}{row.sent_at && `, sent ${when(row.sent_at)}`}{row.approved_by === "auto-send" && " (auto-send)"}</dd></div>
        )}
      </dl>
      <details>
        <summary>Notes{row.notes ? " (1)" : ""}</summary>
        <textarea rows={3} aria-label={`Notes for ${row.company}`} value={notes} onChange={(e) => setNotes(e.target.value)} />
        <button type="button" onClick={() => save({})}>Save notes</button>
      </details>
      <div className="card-foot">
        <TargetActions target={row.target} row={row} />
        <span className="row">
          <External button href={row.url}>{row.kind === "job" ? "View and apply" : "Website"}</External>
          <label htmlFor={id} className="muted">Outcome</label>
          <select id={id} value={row.outcome || ""} onChange={(e) => save({ outcome: e.target.value || null })}>
            <option value="">Not recorded</option>
            {Object.entries(OUTCOMES).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </span>
      </div>
    </li>
  );
}
