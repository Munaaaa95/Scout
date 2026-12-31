import { useEffect, useState } from "react";
import { go } from "../App.jsx";
import { api, PURPOSE, when } from "../api.js";
import { useScout } from "../context.js";
import { Badge, Downloads, Empty, External, Loading, Note, Page, Removed, TaskButton } from "../ui.jsx";

const TABS = { draft: "To review", approved: "Approved", sent: "Sent", discarded: "Discarded" };
const tabOf = (status) => (status === "sending" ? "approved" : status);

export default function Emails() {
  const { profileId, route, read, status } = useScout();
  const selected = route[1];
  const [all, setAll] = useState(null);
  const [tab, setTab] = useState("draft");
  const load = () => read(`/profiles/${profileId}/outreach`).then((r) => r && setAll(r));
  useEffect(() => { load(); }, [profileId, status]);
  const chosen = all?.find((o) => o.id === selected);
  useEffect(() => { if (chosen) setTab(tabOf(chosen.status)); }, [chosen?.id, chosen?.status]);

  if (!all) return <Page title="Emails"><Loading /></Page>;
  const shown = all.filter((o) => tabOf(o.status) === tab);
  const open = chosen && tabOf(chosen.status) === tab ? chosen : null;
  return (
    <Page title="Emails" intro={status.auto_send ? "Auto-send is on: emails that pass every check go out by themselves." : "Nothing is sent until you approve it and choose Send."}>
      <div className="tabs" role="group" aria-label="Email status">
        {Object.entries(TABS).map(([key, label]) => (
          <button key={key} type="button" aria-pressed={tab === key} onClick={() => { setTab(key); go("emails"); }}>
            {label} <span className="n">{all.filter((o) => tabOf(o.status) === key).length}</span>
          </button>
        ))}
      </div>
      {!shown.length ? <Empty title="Nothing here">{tab === "draft" && "Draft an email from Jobs or Applications and it will wait here."}</Empty> : (
        <div className={"mail" + (open ? " has-open" : "")}>
          <ul className="mail-list">
            {shown.map((o) => (
              <li key={o.id}>
                <a href={`#/emails/${o.id}`} aria-current={o.id === open?.id ? "true" : undefined}>
                  <strong>{o.company || "Unknown company"}</strong>
                  <span>{o.job_title || PURPOSE[o.purpose]}</span>
                  <span className="muted">{o.to || "No recipient yet"}</span>
                  {o.status === "draft" && o.report.hold_reasons.length > 0 && <Badge tone="mid">Needs you</Badge>}
                </a>
              </li>
            ))}
          </ul>
          {open ? <Editor key={open.id + open.updated_at} email={open} reload={load} /> : <Empty title="Choose an email to read" />}
        </div>
      )}
    </Page>
  );
}

const LABELS = {
  interested: "Interested", question: "They asked a question", not_now: "Not right now", wrong_person: "Wrong person",
  not_interested: "Not interested", unsubscribe: "Asked you to stop", out_of_office: "Out of office", other: "Reply",
};

function History({ email: o, reload }) {
  const { run, read, refresh, confirm } = useScout();
  const [h, setH] = useState(null);
  const [text, setText] = useState("");
  const load = async () => { const r = await read(`/outreach/${o.id}/history`); if (r) setH(r); };
  useEffect(() => { load(); }, [o.id, o.updated_at]);
  if (!h) return null;
  const followUp = () => run("follow-up", async () => {
    const f = await api(`/outreach/${o.id}/follow-up`, { method: "POST" });
    await reload(); await refresh(); go(`emails/${f.id}`);
  }, "Follow-up drafted. Read it before you approve it.");
  const reply = () => run("reply", async () => {
    await api(`/outreach/${o.id}/reply`, { method: "POST", json: { text } });
    setText(""); await load(); await refresh();
  }, "Reply recorded.");
  const bounced = async () => {
    if (await confirm("Did this email bounce?", `Scout will never write to ${o.to} again, and will pause all sending until you turn it back on.`, "Yes, it bounced"))
      run("bounce", async () => { await api(`/outreach/${o.id}/bounced`, { method: "POST" }); await refresh(); }, "Recorded. Sending is paused.");
  };
  return (
    <>
      {o.status === "sent" && (
        <section className="panel">
          <h3>Did they reply?</h3>
          <p className="muted">Scout can't read your inbox. Paste the reply and it explains it and suggests an answer for you to send.</p>
          <textarea rows={4} aria-label="Reply you received" maxLength={20000} value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row">
            <TaskButton task="reply" className="primary" busyLabel="Reading…" disabled={text.trim().length < 2} onClick={reply}>Read this reply</TaskButton>
            <TaskButton task="follow-up" busyLabel="Writing…" disabled={Boolean(h.follow_up_blocked)} onClick={followUp}>Draft a follow-up</TaskButton>
            <button type="button" className="quiet" onClick={bounced}>It bounced</button>
          </div>
          {h.follow_up_blocked && <p className="muted">{h.follow_up_blocked}</p>}
          {h.replies.map((r) => (
            <Note key={r.received_at}><strong>{LABELS[r.label]}</strong> {r.summary}
              {r.answer && <><p className="answer">{r.answer}</p><button type="button" onClick={() => run("copy", () => navigator.clipboard.writeText(r.answer), "Copied.")}>Copy answer</button></>}</Note>
          ))}
        </section>
      )}
      {h.versions.length > 0 && (
        <details><summary>Earlier versions ({h.versions.length})</summary>
          {h.versions.map((v, i) => <div key={i}><p className="muted">Replaced {when(v.replaced_at)}</p><p><strong>{v.subject}</strong></p><p className="prose">{v.body}</p></div>)}</details>
      )}
    </>
  );
}

function Editor({ email: o, reload }) {
  const { run, refresh, confirm, busy } = useScout();
  const [to, setTo] = useState(o.to || "");
  const [subject, setSubject] = useState(o.subject);
  const [body, setBody] = useState(o.body);
  const editable = o.status === "draft" || o.status === "approved";
  const task = `email-${o.id}`;
  const working = busy[task];

  const changes = {};
  if (to.trim() && to.trim() !== (o.to || "")) changes.to = to.trim();
  if (subject !== o.subject) changes.subject = subject;
  if (body !== o.body) changes.body = body;
  const edited = Object.keys(changes).length > 0;

  const put = (json) => api(`/outreach/${o.id}`, { method: "PUT", json });
  const post = (what, json) => api(`/outreach/${o.id}/${what}`, { method: "POST", json });
  const act = (fn, done) => run(task, async () => {
    let failed;
    try { await fn(); } catch (e) { failed = e; }
    // After a failed save the form keeps your text; other failures can change the email, so show the latest.
    if (!failed || !edited) { await reload(); await refresh(); }
    if (failed) throw failed;
  }, done);
  const send = async () => {
    if (await confirm(`Send to ${o.to}?`, `"${o.subject}" will be sent from your Gmail now. This can't be undone.`, "Send email"))
      act(() => post("send", { confirm: true }), "Email sent.");
  };
  const discard = async () => {
    if (await confirm("Discard this email?", "It won't be sent, and you can't bring it back. You can draft a new one.", "Discard"))
      act(() => post("discard"), "Email discarded.");
  };

  return (
    <article className="editor">
      <a className="back" href="#/emails">Back to list</a>
      <div className="section-head">
        <h2>{o.company || "Unknown company"}</h2>
        <span className="muted">{o.status === "sent" ? `Sent ${when(o.sent_at)}` : o.approved_by ? `Approved by ${o.approved_by}` : PURPOSE[o.purpose]}</span>
      </div>
      {o.error && <Note strong>{o.error}</Note>}
      {o.status === "draft" && o.report.hold_reasons.map((h, i) => <Note strong key={i}>{h}</Note>)}
      {editable && o.report.warnings.length > 0 && <Note><ul>{o.report.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></Note>}
      <fieldset disabled={!editable || working}>
        <label className="field"><span className="label">To{o.to_source && ` (from ${o.to_source})`}</span>
          <input type="email" value={to} placeholder="recipient@company.com" onChange={(e) => setTo(e.target.value)} /></label>
        <label className="field"><span className="label">Subject</span>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
        {editable && o.report.subject_options.filter((s) => s !== subject).length > 0 && (
          <div className="options"><span className="muted">Or use</span>{o.report.subject_options.filter((s) => s !== subject).map((s) => <button key={s} type="button" onClick={() => setSubject(s)}>{s}</button>)}</div>
        )}
        <label className="field"><span className="label">Message</span>
          <textarea rows={16} value={body} onChange={(e) => setBody(e.target.value)} /></label>
      </fieldset>
      <div className="attachments">
        <span className="label">Attachments</span>
        {o.tailored_cv_id && <span>CV <Downloads kind="cv" id={o.tailored_cv_id} /></span>}
        {o.cover_letter_id && <span>Cover letter <Downloads kind="letter" id={o.cover_letter_id} /></span>}
        {!o.tailored_cv_id && !o.cover_letter_id && <span className="muted">None</span>}
        {editable && o.job_id != null && (
          <button type="button" disabled={working} onClick={() => act(() => put({ ...changes, attach_cv: !o.tailored_cv_id }))}>{o.tailored_cv_id ? "Remove CV" : "Attach CV"}</button>
        )}
        {editable && (
          <button type="button" disabled={working} onClick={() => act(() => put({ ...changes, attach_cover_letter: !o.cover_letter_id }))}>{o.cover_letter_id ? "Remove letter" : "Attach letter"}</button>
        )}
      </div>
      {editable && (
        <div className="row bar">
          {o.status === "draft" && (
            <TaskButton task={task} className="primary" onClick={() => act(async () => { if (edited) await put(changes); await post("approve"); }, "Approved. Send it when you're ready.")}>
              {edited ? "Save and approve" : "Approve"}
            </TaskButton>
          )}
          {o.status === "approved" && !edited && <TaskButton task={task} className="primary" busyLabel="Sending…" onClick={send}>Send now</TaskButton>}
          {edited && <button type="button" disabled={working} onClick={() => act(() => put(changes), o.status === "approved" ? "Saved. It needs approving again." : "Saved.")}>Save changes</button>}
          {!edited && <button type="button" disabled={working} onClick={() => act(() => post("gmail-draft"), "It's in your Gmail drafts.")}>Copy to Gmail drafts</button>}
          <button type="button" disabled={working} onClick={discard}>Discard</button>
        </div>
      )}
      <History email={o} reload={reload} />
      <Removed items={o.report.removed} />
      <details>
        <summary>Company research ({o.research.facts.length})</summary>
        {o.research.about && <p>{o.research.about}</p>}
        <ul>{o.research.facts.map((f, i) => <li key={i}>{f.text} <External href={f.source_url}>Source</External></li>)}</ul>
        {o.research.site_error && <p className="muted">{o.research.site_error}</p>}
      </details>
    </article>
  );
}
