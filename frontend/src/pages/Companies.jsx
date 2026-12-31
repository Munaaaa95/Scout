import { useEffect, useRef, useState } from "react";
import { api, plural, PURPOSE, when } from "../api.js";
import { useScout } from "../context.js";
import { NoLetterNote, useSiwesLetter } from "../SiwesLetter.jsx";
import { Badge, ButtonLink, Empty, Field, Loading, Note, Page, TaskButton } from "../ui.jsx";

const TONE = { suggested: "light", drafted: "dark", working: "mid", pending: "outline", failed: "dashed", skipped: "muted" };
const total = (counts) => Object.values(counts).reduce((a, b) => a + b, 0);

export default function Companies() {
  const { profileId, profile, status, run, read, refresh, notify } = useScout();
  const [lists, setLists] = useState(null);
  const [file, setFile] = useState(null);
  const [purpose, setPurpose] = useState("job");
  const [role, setRole] = useState("");
  const input = useRef(null);
  const load = () => read(`/profiles/${profileId}/company-lists`).then((r) => r && setLists(r));
  useEffect(() => { load(); }, [profileId, status]);
  const s = profile.preferences.siwes;
  const [letter] = useSiwesLetter();
  const siwesMissing = purpose === "siwes" && !(s?.level && s?.duration && s?.start_date);

  const upload = () => run("upload-list", async () => {
    const p = new URLSearchParams({ purpose, filename: file.name });
    if (role.trim()) p.set("role", role.trim());
    const made = await api(`/profiles/${profileId}/company-lists?${p}`, { method: "POST", body: file, type: file.type || "text/csv" });
    setFile(null); input.current.value = "";
    await refresh();
    notify(`${plural(total(made.counts), "company", "companies")} added. Scout works through them one at a time.`);
  });

  return (
    <Page title="Company lists" intro="Upload many companies at once. Scout researches each one and drafts an email."
      actions={<ButtonLink href="#/write">Email just one company</ButtonLink>}>
      <section className="panel">
        <div className="form-grid">
          <Field label="Spreadsheet" hint="CSV or Excel. Needs a Company column. Email, Website, Contact name, Role and Purpose are optional.">
            <input ref={input} type="file" accept=".csv,.xlsx" onChange={(e) => setFile(e.target.files[0] || null)} />
          </Field>
          <Field label="Asking for" hint="Used for rows without a Purpose.">
            <select value={purpose} onChange={(e) => setPurpose(e.target.value)}>{Object.entries(PURPOSE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          </Field>
          <Field label="Role or area (optional)"><input value={role} maxLength={100} placeholder="Software engineering" onChange={(e) => setRole(e.target.value)} /></Field>
        </div>
        {purpose === "siwes" && letter === null && <NoLetterNote />}
        {siwesMissing && <Note strong>SIWES emails must state your level, duration and dates. <a href="#/settings">Add them in Settings</a> first, or each email will wait for you.</Note>}
        {status.auto_send && <Note strong>Auto-send is on. The first email to each company still waits for you; after that, ones that pass every check go out by themselves.</Note>}
        <TaskButton task="upload-list" className="primary" busyLabel="Uploading…" disabled={!file} onClick={upload}>
          Upload and draft emails
        </TaskButton>
      </section>
      <h2>Your lists</h2>
      {!lists ? <Loading /> : !lists.length ? <Empty title="No lists yet" /> : lists.map((l) => <List key={l.id} list={l} />)}
    </Page>
  );
}

function List({ list }) {
  const { run, read, refresh, status } = useScout();
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(null);
  const c = list.counts, all = total(c), done = (c.drafted || 0) + (c.failed || 0) + (c.skipped || 0) + (c.suggested || 0);
  useEffect(() => {
    if (open) read(`/company-lists/${list.id}`).then((r) => r && setRows(r.rows));
  }, [open, status]);
  return (
    <section className="panel">
      <div className="section-head">
        <div><h3>{list.filename || "Upload"}</h3><p className="muted">{[PURPOSE[list.purpose], list.role, when(list.created_at)].filter(Boolean).join(" · ")}</p></div>
        {c.failed > 0 && <TaskButton task={`retry-${list.id}`} onClick={() => run(`retry-${list.id}`, async () => { await api(`/company-lists/${list.id}/retry`, { method: "POST" }); await refresh(); }, "Trying again.")}>Retry {c.failed} failed</TaskButton>}
      </div>
      <progress max={all || 1} value={done} aria-label={`${done} of ${all} done`} />
      <details onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>{c.suggested ? `${plural(all, "company", "companies")}. Draft emails from Applications` : `${done} of ${all} done`}</summary>
        {rows ? (
          <ul className="plain-list">{rows.map((r) => (
            <li key={r.id}><span><strong>{r.name}</strong> <span className="muted">{r.error || r.email || "No email address"}</span></span>
              <span className="row">{r.outreach_id && <ButtonLink href={`#/emails/${r.outreach_id}`}>Open email</ButtonLink>}<Badge tone={TONE[r.status]}>{r.status}</Badge></span></li>
          ))}</ul>
        ) : open && <Loading />}
      </details>
    </section>
  );
}
