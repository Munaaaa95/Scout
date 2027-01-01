import { useEffect, useState } from "react";
import { api, day, plural, when } from "../api.js";
import { useScout } from "../context.js";
import { Badge, Field, Loading, Note, Page, TaskButton } from "../ui.jsx";

const JOIN = [
  ["invite", "People I invite", "Only the emails you add below can create an account."],
  ["open", "Anyone", "Anyone who can open Scout can create an account and use your Gemini allowance."],
  ["closed", "Nobody new", "People who already have accounts can still sign in."],
];
const CAPS = [["person_daily_tokens", "Each person, in 24 hours", "You aren't held to this one."], ["total_daily_tokens", "Everyone together, in 24 hours", "Includes you."], ["total_monthly_tokens", "Everyone together, in 30 days", "Includes you."]];
const n = (x) => x.toLocaleString();

/** For Scout's owner only: who may join, and how much Gemini they may use. */
export default function People() {
  const { run, read, confirm } = useScout();
  const [o, setO] = useState(null);
  const [caps, setCaps] = useState(null);
  const [email, setEmail] = useState("");
  const load = async () => {
    const r = await read("/owner");
    if (!r) return;
    setO(r);
    setCaps((c) => c || Object.fromEntries(CAPS.map(([k]) => [k, r.settings[k] ?? ""])));
  };
  useEffect(() => { load(); }, []);
  if (!o) return <Loading />;
  const save = (json, done) => run("site", async () => { await api("/owner/settings", { method: "PUT", json }); await load(); }, done);
  const choose = async (value) => {
    if (value === o.settings.signups) return;
    if (value === "open" && !await confirm("Let anyone join?", "Anyone who can open Scout will be able to create an account and use your Gemini allowance, up to the caps on this page.", "Let anyone join")) return;
    save({ signups: value }, "Saved.");
  };
  const block = async (p) => {
    if (!p.blocked && !await confirm(`Block ${p.name}?`, "They're signed out, and their searches and emails stop. Nothing of theirs is deleted, and you can let them back in.", "Block")) return;
    run("block", async () => { await api(`/owner/people/${p.id}`, { method: "PUT", json: { blocked: !p.blocked } }); await load(); }, p.blocked ? "They can sign in again." : "Blocked.");
  };
  return (
    <Page title="People and limits" intro="Only you, Scout's owner, can see this page. You can't see anyone's CV or emails.">
      {!o.mail_on && <Note strong><p><strong>Scout's email isn't set up,</strong> so it can't check that people own the email they sign up with, and accounts can only be created on this computer. Add the SCOUT_SMTP settings to the .env file, then restart Scout.</p></Note>}
      <section className="panel">
        <h2 id="join-label">Who can join</h2>
        <div className="choices" role="radiogroup" aria-labelledby="join-label">
          {JOIN.map(([value, name, text]) => (
            <label key={value} className="choice"><input type="radio" name="join" checked={o.settings.signups === value} onChange={() => choose(value)} />
              <span><strong>{name}</strong><span className="muted">{text}</span></span></label>
          ))}
        </div>
        {o.settings.signups === "invite" && <>
          <form className="filters" onSubmit={(e) => { e.preventDefault(); run("invite", async () => { await api("/owner/invites", { method: "POST", json: { email } }); setEmail(""); await load(); }, "Added. Now send them Scout's address yourself."); }}>
            <input required type="email" aria-label="Email to invite" placeholder="friend@example.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            <TaskButton task="invite" type="submit">Invite</TaskButton>
          </form>
          <p className="muted">Scout doesn't email them. Send them its address and tell them to sign up with this email.</p>
          <ul className="plain-list">{o.invites.map((i) => <li key={i}><span><strong>{i}</strong> <span className="muted">Not joined yet</span></span>
            <button type="button" onClick={() => run("uninvite", async () => { await api(`/owner/invites/${encodeURIComponent(i)}`, { method: "DELETE" }); await load(); }, "Invitation taken back.")}>Take back</button></li>)}</ul>
        </>}
      </section>
      <form className="panel" onSubmit={(e) => { e.preventDefault(); save(Object.fromEntries(CAPS.map(([k]) => [k, caps[k] === "" ? null : +caps[k]])), "Caps saved."); }}>
        <h2>Gemini caps</h2>
        <p><strong>{n(o.tokens_today)}</strong> tokens used by everyone in the last 24 hours, <strong>{n(o.tokens_month)}</strong> in 30 days. <span className="muted">Nobody else can change these. At a cap, Scout stops asking Gemini for them.</span></p>
        <div className="form-grid">{CAPS.map(([k, label, hint]) => <Field key={k} label={label} hint={hint}><input type="number" min="1" placeholder="No cap" value={caps[k]} onChange={(e) => setCaps({ ...caps, [k]: e.target.value })} /></Field>)}</div>
        <TaskButton task="site" type="submit" className="primary" busyLabel="Saving…">Save caps</TaskButton>
      </form>
      <section className="panel">
        <h2>{plural(o.people.length, "person", "people")}</h2>
        <ul className="plain-list">{o.people.map((p) => (
          <li key={p.id}><span><strong>{p.name}</strong> <span className="muted">{p.email}. Joined {day(p.joined)}. {n(p.tokens_today)} tokens in 24 hours, {n(p.tokens_month)} in 30 days.</span></span>
            {p.owner ? <Badge>Owner</Badge> : <span className="row">{p.blocked ? <Badge tone="dark">Blocked</Badge> : o.mail_on && !p.confirmed && <Badge>Email not confirmed</Badge>}
              <button type="button" onClick={() => block(p)}>{p.blocked ? "Let back in" : "Block"}</button></span>}</li>
        ))}</ul>
      </section>
      <section className="panel"><h2>Backups</h2>
        {!o.cloud_backup.on ? <p className="muted">Kept on this computer only, so losing it would lose them too. Add the B2 settings to the .env file to send an encrypted copy to Backblaze each day.</p>
          : <><p>{o.cloud_backup.last ? <>Last sent to Backblaze <strong>{when(o.cloud_backup.last)}</strong>, encrypted.</> : "Nothing has reached Backblaze yet."}</p>
            {o.cloud_backup.error && <Note strong><strong>The last try didn't work.</strong> {o.cloud_backup.error}</Note>}
            <p className="muted">Keep a copy of Scout's key file, secrets/scout.key, somewhere other than this computer. Without it these backups can't be opened.</p></>}
      </section>
      {o.mail_on && <section className="panel"><h2>Scout's own email</h2><p className="muted">Used only for sign-up and password codes. Job emails always go from each person's Gmail.</p>
        <TaskButton task="test-email" busyLabel="Sending…" onClick={() => run("test-email", () => api("/owner/test-email", { method: "POST" }), "Sent. Check your inbox.")}>Send me a test email</TaskButton></section>}
    </Page>
  );
}
