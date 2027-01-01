import { useEffect, useState } from "react";
import { go } from "../App.jsx";
import { api, day, plural, splitList, when } from "../api.js";
import { useScout } from "../context.js";
import Account from "../Account.jsx";
import SiwesLetter from "../SiwesLetter.jsx";
import { ButtonLink, Field, Page, TaskButton } from "../ui.jsx";

export default function Settings() {
  const { status, profile, run, refresh, confirm } = useScout();
  const choose = async (tier) => {
    if (tier === status.tier) return;
    if (tier === 4 && !await confirm("Turn on automatic sending?", "After you've approved a first email to a company, later ones to it that pass Scout's checks go out from your Gmail without asking you.", "Turn on")) return;
    run("tier", async () => { await api("/settings", { method: "PUT", json: { tier } }); await refresh(); }, "Saved.");
  };
  return (
    <Page title="Settings">
      <Account />
      <section className="panel">
        <h2>Connections</h2>
        <ul className="plain-list">
          <li><span><strong>Gmail</strong> <span className="muted">{status.gmail.connected ? status.gmail.email : status.gmail.detail}</span></span>
            <ButtonLink primary={!status.gmail.connected} href="/gmail/connect" target="_blank" rel="noreferrer">{status.gmail.connected ? "Connect again" : "Connect Gmail"}</ButtonLink></li>
          <li><span><strong>Gemini</strong> <span className="muted">{status.gemini.configured ? "API key added" : "Add GEMINI_API_KEY to the .env file, then restart Scout"}</span></span></li>
          <li><span><strong>LaTeX</strong> <span className="muted">{status.latex ? "Installed. Your PDFs are made with it." : "Not installed, so Scout draws PDFs in the same layout itself. The LaTeX code download still works on Overleaf."}</span></span></li>
        </ul>
        <button type="button" onClick={() => run("check", refresh, "Checked.")}>Check again</button>
      </section>
      <section className="panel">
        <h2 id="tier-label">How emails go out</h2>
        <div className="choices" role="radiogroup" aria-labelledby="tier-label">
          {TIERS.map(([n, name, text]) => (
            <label key={n} className="choice"><input type="radio" name="tier" checked={status.tier === n} onChange={() => choose(n)} />
              <span><strong>{name}</strong><span className="muted">{text}</span></span></label>
          ))}
        </div>
        <p className="muted">Always true: at most {status.max_sends_per_day} emails in 24 hours, never to anyone on the do-not-contact list, and one email per company and role.</p>
      </section>
      <section className="panel">
        <div className="section-head">
          <div><h2 id="pause-label">Pause all sending</h2>
            <p className="muted">{status.paused ? status.pause_reason || "Nothing can be sent, by you or by auto-send." : "Stops every email at once, including auto-send."}</p></div>
          <button type="button" role="switch" className="switch" aria-checked={status.paused} aria-labelledby="pause-label"
            onClick={() => run("pause", async () => { await api("/settings", { method: "PUT", json: { paused: !status.paused } }); await refresh(); }, status.paused ? "Sending is back on." : "Sending is paused.")}><span /></button>
        </div>
      </section>
      <DailySearch />
      <Usage />
      {profile && <Siwes />}
      <DoNotContact />
      {profile && <YourData />}
    </Page>
  );
}

const TIERS = [
  [1, "I send them myself", "Scout only drafts. You copy each email and send it."],
  [2, "I approve each one", "You approve an email, then choose Send."],
  [3, "I can approve several at once", "Ticked emails go out one by one, on weekdays from 9:00 to 17:00."],
  [4, "Automatic after the first", "The first email to a company waits for you. Later ones that pass every check don't."],
];

function useSettings() {
  const { read, run, refresh } = useScout();
  const [s, setS] = useState(null);
  useEffect(() => { read("/settings").then((r) => r && setS(r)); }, []);
  const save = (json, done) => run("settings", async () => { setS(await api("/settings", { method: "PUT", json })); await refresh(); }, done);
  return [s, save];
}

function DailySearch() {
  const [s, save] = useSettings();
  if (!s) return null;
  return (
    <section className="panel"><div className="section-head">
      <div><h2 id="daily-label">Search every day</h2><p className="muted">While Scout is running, it searches the job market once a day for each confirmed CV. Each search uses some of your Gemini allowance.</p></div>
      <button type="button" role="switch" className="switch" aria-checked={s.daily_search} aria-labelledby="daily-label"
        onClick={() => save({ daily_search: !s.daily_search }, s.daily_search ? "Daily search is off." : "Daily search is on.")}><span /></button>
    </div></section>
  );
}

function Usage() {
  const { read } = useScout();
  const [s, save] = useSettings();
  const [u, setU] = useState(null);
  const [f, setF] = useState(null);
  useEffect(() => { read("/usage").then((r) => r && setU(r)); }, [s]);
  useEffect(() => { if (s && !f) setF({ day: s.daily_token_limit ?? "", month: s.monthly_token_limit ?? "" }); }, [s]);
  if (!u || !f) return null;
  const limit = (key, label) => <Field label={label}><input type="number" min="1" placeholder="No limit" value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} /></Field>;
  return (
    <form className="panel" onSubmit={(e) => { e.preventDefault(); save({ daily_token_limit: f.day === "" ? null : +f.day, monthly_token_limit: f.month === "" ? null : +f.month }, "Limits saved."); }}>
      <h2>Gemini use</h2>
      <p><strong>{u.day.tokens.toLocaleString()}</strong> tokens in the last 24 hours, <strong>{u.month.tokens.toLocaleString()}</strong> in 30 days, over {plural(u.month.calls, "request")}. <span className="muted">Counted since this was added to Scout.</span></p>
      <div className="form-grid">{limit("day", "Most tokens in 24 hours")}{limit("month", "Most tokens in 30 days")}</div>
      {u.owner_daily_cap != null && <p>Scout's owner allows each person <strong>{u.owner_daily_cap.toLocaleString()}</strong> tokens in 24 hours. You can set a lower limit of your own.</p>}
      <p className="muted">At a limit, Scout stops asking Gemini until you raise it or time passes.</p>
      <TaskButton task="settings" type="submit" className="primary" busyLabel="Saving…">Save limits</TaskButton>
      <details><summary>Latest requests</summary>
        <ul className="plain-list">{u.calls.slice(0, 40).map((c, i) => <li key={i}><span><strong>{c.name}</strong> <span className="muted">{c.detail}</span></span><span className="muted">{[!c.ok && "Failed", c.kind === "model" && `${(c.tokens_in + c.tokens_out).toLocaleString()} tokens`, when(c.at)].filter(Boolean).join(" · ")}</span></li>)}</ul>
        {!u.calls.length && <p className="muted">None yet.</p>}
      </details>
    </form>
  );
}

function YourData() {
  const { profile, run, read, confirm, loadProfiles } = useScout();
  const [items, setItems] = useState(null);
  const remove = async () => {
    if (!await confirm("Delete this profile?", `This permanently deletes ${profile.profile.full_name}'s CV, matches, applications, letters and email history from Scout. Emails already sent aren't affected. The do-not-contact list is kept. Scout's daily backups still hold a copy for up to a month.`, "Delete everything")) return;
    run("delete-profile", async () => { await api(`/profiles/${profile.id}`, { method: "DELETE" }); await loadProfiles(); go("overview"); }, "Profile deleted.");
  };
  return (
    <section className="panel">
      <h2>Your data</h2>
      <p className="muted">Everything is stored on the computer Scout runs on. CV text and job details are sent to Gemini when Scout needs to read or write something.</p>
      <div className="row">
        <a className="button" href={`/profiles/${profile.id}/export`}>Download my data</a>
        <TaskButton task="delete-profile" busyLabel="Deleting…" onClick={remove}>Delete this profile</TaskButton>
      </div>
      <details onToggle={async (e) => { if (e.currentTarget.open) { const r = await read(`/profiles/${profile.id}/activity`); if (r) setItems(r); } }}>
        <summary>Activity history</summary>
        <ul className="plain-list">{(items || []).map((a, i) => <li key={i}><span><strong>{a.action}</strong> {a.detail}</span><span className="muted">{when(a.at)}</span></li>)}</ul>
      </details>
    </section>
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
      <p className="muted">Only needed if you're asking for a SIWES placement. If you are, boxes marked <span className="req">*</span> must be filled in.</p>
      <div className="form-grid">
        {SIWES.map(([k, label, placeholder]) => <Field key={k} required label={label}><input value={f[k]} placeholder={placeholder} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
        <SiwesLetter />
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
          {r.permanent ? <span className="muted">Permanent</span> : <button type="button" onClick={() => run("remove-dnc", async () => { await api(`/do-not-contact/${encodeURIComponent(r.address)}`, { method: "DELETE" }); await load(); }, "Removed.")}>Remove</button>}</li>
      ))}</ul>
    </section>
  );
}
