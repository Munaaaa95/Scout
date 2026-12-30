import { useEffect, useState } from "react";
import { api, day, splitList } from "../api.js";
import { useScout } from "../context.js";
import { Field, Page, TaskButton } from "../ui.jsx";

export default function Settings() {
  const { status, profile, run, refresh, confirm } = useScout();
  const toggle = async () => {
    const on = !status.auto_send;
    if (on && !await confirm("Turn on auto-send?", "Emails that pass Scout's checks will be sent from your Gmail without asking you first.", "Turn on")) return;
    run("auto-send", async () => { await api("/settings", { method: "PUT", json: { auto_send: on } }); await refresh(); }, on ? "Auto-send is on." : "Auto-send is off.");
  };
  return (
    <Page title="Settings">
      <section className="panel">
        <h2>Connections</h2>
        <ul className="plain-list">
          <li><span><strong>Gmail</strong> <span className="muted">{status.gmail.connected ? status.gmail.email : status.gmail.detail}</span></span>
            <a href="/gmail/connect" target="_blank" rel="noreferrer">{status.gmail.connected ? "Connect again" : "Connect"}</a></li>
          <li><span><strong>Gemini</strong> <span className="muted">{status.gemini.configured ? "API key added" : "Add GEMINI_API_KEY to the .env file, then restart Scout"}</span></span></li>
        </ul>
        <button type="button" onClick={() => run("check", refresh, "Checked.")}>Check again</button>
      </section>
      <section className="panel">
        <div className="section-head">
          <div><h2 id="auto-label">Auto-send</h2>
            <p className="muted">{status.auto_send ? "Emails that pass every check are sent without asking you." : "Every email waits for your approval."} The limit of {status.max_sends_per_day} emails in 24 hours and the do-not-contact list always apply.</p></div>
          <button type="button" role="switch" className="switch" aria-checked={status.auto_send} aria-labelledby="auto-label" onClick={toggle}><span /></button>
        </div>
      </section>
      {profile && <Siwes />}
      <DoNotContact />
    </Page>
  );
}

const SIWES = [["institution", "Institution"], ["course", "Course"], ["level", "Level", "300 level"], ["duration", "Duration", "six months"], ["start_date", "Start", "June 2027"], ["end_date", "End", "November 2027"]];

function Siwes() {
  const { profile, run, refresh } = useScout();
  const saved = profile.preferences.siwes || {};
  const [f, setF] = useState(() => ({
    ...Object.fromEntries(SIWES.map(([k]) => [k, saved[k] || ""])),
    documents: (saved.documents || ["a letter of introduction", "a log book", "ITF forms"]).join(", "),
  }));
  const save = (e) => {
    e.preventDefault();
    run("save-siwes", async () => {
      const siwes = { ...Object.fromEntries(SIWES.map(([k]) => [k, f[k].trim() || null])), documents: splitList(f.documents) };
      await api(`/profiles/${profile.id}/preferences`, { method: "PUT", json: { ...profile.preferences, siwes } });
      await refresh();
    }, "SIWES details saved.");
  };
  return (
    <form className="panel" onSubmit={save}>
      <h2>SIWES details</h2>
      <p className="muted">Only needed if you're asking for a SIWES placement.</p>
      <div className="form-grid">
        {SIWES.map(([k, label, placeholder]) => <Field key={k} label={label}><input value={f[k]} placeholder={placeholder} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
        <Field wide label="Documents your school provides" hint="Separate with commas. Check with your SIWES unit."><input value={f.documents} onChange={(e) => setF({ ...f, documents: e.target.value })} /></Field>
      </div>
      <TaskButton task="save-siwes" type="submit" className="primary" busyLabel="Saving…">Save SIWES details</TaskButton>
    </form>
  );
}

function DoNotContact() {
  const { run, read } = useScout();
  const [rows, setRows] = useState([]);
  const [address, setAddress] = useState("");
  const [reason, setReason] = useState("");
  const load = async () => { const found = await read("/do-not-contact"); if (found) setRows(found); };
  useEffect(() => { load(); }, []);
  const add = (e) => {
    e.preventDefault();
    run("add-dnc", async () => {
      await api("/do-not-contact", { method: "POST", json: { address: address.trim(), reason: reason.trim() || null } });
      setAddress(""); setReason("");
      await load();
    }, "Added.");
  };
  return (
    <section className="panel">
      <h2>Do not contact</h2>
      <p className="muted">Scout never emails these. It can't read your inbox, so add anyone who says no or whose address bounces.</p>
      <form className="filters" onSubmit={add}>
        <input required aria-label="Address or domain" placeholder="hr@company.com or @company.com" value={address} onChange={(e) => setAddress(e.target.value)} />
        <input aria-label="Reason" placeholder="Reason (optional)" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
        <TaskButton task="add-dnc" type="submit">Add</TaskButton>
      </form>
      <ul className="plain-list">{rows.map((r) => (
        <li key={r.address}><span><strong>{r.address}</strong> <span className="muted">{[r.reason, day(r.created_at)].filter(Boolean).join(" · ")}</span></span>
          <button type="button" className="quiet" onClick={() => run("remove-dnc", async () => { await api(`/do-not-contact/${encodeURIComponent(r.address)}`, { method: "DELETE" }); await load(); }, "Removed.")}>Remove</button></li>
      ))}</ul>
    </section>
  );
}
