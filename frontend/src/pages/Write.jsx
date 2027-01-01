import { useState } from "react";
import { go } from "../App.jsx";
import { api, PURPOSE } from "../api.js";
import { useScout } from "../context.js";
import { NoPitchNote } from "./Pitch.jsx";
import { NoLetterNote, useSiwesLetter } from "../SiwesLetter.jsx";
import { Field, Note, Page, RequiredKey, TaskButton } from "../ui.jsx";

const BLANK = { to: "", company: "", role: "", purpose: "job", hiring: "no", details: "", to_name: "", website: "", asked_for_cv: false };

// For when an email address is all you have: no posting, no website.
export default function Write() {
  const { profile, run, refresh, busy, hasCv } = useScout();
  const [f, setF] = useState(BLANK);
  const on = (key) => ({ value: f[key], onChange: (e) => setF({ ...f, [key]: e.target.value }) });
  const s = profile.preferences.siwes;
  const [letter] = useSiwesLetter();
  const siwesMissing = f.purpose === "siwes" && !(s?.level && s?.duration && s?.start_date);
  const hiring = f.hiring === "yes";
  const draft = (e) => {
    e.preventDefault();
    run("direct-email", async () => {
      const o = await api(`/profiles/${profile.id}/direct-emails`, { method: "POST", json: {
        ...f, to: f.to.trim(), hiring, asked_for_cv: hiring && f.asked_for_cv, details: f.details.trim() || null, to_name: f.to_name.trim() || null, website: f.website.trim() || null } });
      await refresh();
      go(o.status === "draft" ? `review/${o.id}` : `emails/${o.id}`);
    }, "Email drafted. Check it before you approve it.");
  };
  return (
    <Page title="Email a company" intro="Have an email address but no job posting? Fill this in and Scout drafts the email for you to check.">
      {!hasCv ? <Note>Scout writes these emails from your CV, so you'll need one to draft. <a href="#/profile">Add your CV</a></Note> : !profile.confirmed_at && <Note strong><strong>Confirm your CV details first.</strong> Scout writes from them. <a href="#/profile">Check my details</a></Note>}
      {!profile.preferences.journey && <NoPitchNote />}
      <form className="panel" onSubmit={draft}>
        <RequiredKey />
        <div className="form-grid">
          <Field required label="Their email address"><input type="email" maxLength={254} placeholder="hr@company.com" {...on("to")} /></Field>
          <Field required label="Company"><input maxLength={200} {...on("company")} /></Field>
          <Field required label="Role or area"><input maxLength={100} placeholder="Software engineering" {...on("role")} /></Field>
          <Field required label="Asking for"><select {...on("purpose")}>{Object.entries(PURPOSE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Who to greet (optional)" hint="Otherwise Scout greets the company's team."><input maxLength={100} placeholder="Ms Okafor" {...on("to_name")} /></Field>
          <Field label="Their website (optional)" hint="Scout reads it to connect your work to theirs. Emails are much stronger with it."><input maxLength={500} placeholder="company.com" {...on("website")} /></Field>
        </div>
        <fieldset className="choices"><legend className="label">Are they hiring for this?</legend>
          {[["no", "I don't know", "The email asks whether they have an opening."], ["yes", "Yes, they're hiring", "The email applies for the role."]].map(([k, name, text]) => (
            <label key={k} className="choice"><input type="radio" name="hiring" checked={f.hiring === k} onChange={() => setF({ ...f, hiring: k })} />
              <span><strong>{name}</strong><span className="muted">{text}</span></span></label>
          ))}
        </fieldset>
        {hiring && <label className="check"><input type="checkbox" checked={f.asked_for_cv} onChange={(e) => setF({ ...f, asked_for_cv: e.target.checked })} /> They asked for a CV. Tailor mine and attach it.</label>}
        <Field wide label="What do you know or like about them? (optional)" hint="Say what drew you to them, how you heard, or paste the advert. Scout may use this as fact, so keep it true.">
          <textarea rows={5} maxLength={12000} {...on("details")} /></Field>
        {f.purpose === "siwes" && letter === null && <NoLetterNote />}
        {siwesMissing && <Note strong>SIWES emails must state your level, duration and dates. <a href="#/settings">Add them in Settings</a> first.</Note>}
        <div className="row"><TaskButton task="direct-email" type="submit" className="primary" busyLabel="Drafting…" disabled={(hasCv && !profile.confirmed_at) || siwesMissing}>Draft the email</TaskButton>
          <span className="muted">{busy["direct-email"] ? "This can take a minute or two. You can use other pages meanwhile." : "Nothing is sent until you approve it."}</span></div>
      </form>
    </Page>
  );
}
