import { useState } from "react";
import { go } from "../App.jsx";
import { api, plural, splitList } from "../api.js";
import { useScout } from "../context.js";
import { Empty, External, Field, Note, Page, TaskButton } from "../ui.jsx";
import { JOB_TYPES } from "../SearchPanel.jsx";
import UploadCv from "../UploadCv.jsx";

const TABS = { details: "CV details", preferences: "What you want and your story", portfolio: "Portfolio" };

export default function Profile() {
  const { profile, route } = useScout();
  const [replacing, setReplacing] = useState(false);
  if (!profile) return <Page title="Your CV and details" intro="Upload your CV and Scout fills in the rest for you to check."><UploadCv /></Page>;
  const tab = TABS[route[1]] ? route[1] : "details";
  const Tab = { details: Details, preferences: Preferences, portfolio: Portfolio }[tab];
  return (
    <Page title="Your CV and details" intro="Your CVs, letters and emails are built only from what's here."
      actions={<button type="button" aria-expanded={replacing} onClick={() => setReplacing(!replacing)}>Upload a new CV</button>}>
      {replacing && <><p className="muted">This starts a separate profile with its own matches and applications. You can switch between them in the menu.</p><UploadCv /></>}
      {!profile.confirmed_at && <Note strong><strong>Is everything here right?</strong> Correct anything Scout misread, then choose Save and confirm at the bottom of CV details. Scout won't search or write until you do.</Note>}
      <div className="tabs" role="group" aria-label="Profile section">
        {Object.entries(TABS).map(([k, label]) => <button key={k} type="button" aria-pressed={k === tab} onClick={() => go(`profile/${k}`)}>{label}</button>)}
      </div>
      <Tab key={profile.id} />
    </Page>
  );
}

const lines = (text) => text.split("\n").map((s) => s.trim()).filter(Boolean);
const clean = (item) => Object.fromEntries(Object.entries(item).map(([k, v]) => [k, typeof v === "string" ? v.trim() || null : v]));

function Details() {
  const { profile, run, refresh } = useScout();
  const [cv, setCv] = useState(() => ({
    ...profile.profile,
    skills: profile.profile.skills.join(", "), languages: profile.profile.languages.join(", "),
    links: profile.profile.links.join("\n"), certifications: profile.profile.certifications.join("\n"),
    experience: profile.profile.experience.map((x) => ({ ...x, highlights: x.highlights.join("\n") })),
  }));
  const set = (key) => (value) => setCv((old) => ({ ...old, [key]: value }));
  const text = (key, label, props) => <Field label={label} {...props}><input value={cv[key] || ""} onChange={(e) => set(key)(e.target.value)} /></Field>;
  const area = (key, label, hint, rows = 3) => <Field wide label={label} hint={hint}><textarea rows={rows} value={cv[key] || ""} onChange={(e) => set(key)(e.target.value)} /></Field>;
  const save = (e) => {
    e.preventDefault();
    run("save-cv", async () => {
      const json = {
        ...clean(cv), skills: splitList(cv.skills), languages: splitList(cv.languages),
        links: lines(cv.links), certifications: lines(cv.certifications),
        experience: cv.experience.map((x) => ({ ...clean(x), highlights: lines(x.highlights) })),
        education: cv.education.map(clean), projects: cv.projects.map(clean),
      };
      await api(`/profiles/${profile.id}/profile`, { method: "PUT", json });
      await api(`/profiles/${profile.id}/confirm`, { method: "POST" });
      await refresh();
    }, "Details saved and confirmed.");
  };
  return (
    <form onSubmit={save}>
      <section className="panel"><h2>About you</h2><div className="form-grid">
        <Field label="Full name"><input required value={cv.full_name} onChange={(e) => set("full_name")(e.target.value)} /></Field>
        {text("headline", "Headline")}{text("email", "Email")}{text("phone", "Phone")}{text("location", "Location")}
        {area("summary", "Summary")}
        {area("skills", "Skills", "Separate with commas. Scout never adds a skill that isn't here.")}
        {area("links", "Links", "One per line.")}
      </div></section>
      <Entries title="Experience" one="role" items={cv.experience} onChange={set("experience")} blank={{ title: "", company: "", is_current: false, highlights: "" }}
        fields={[["title", "Job title", "required"], ["company", "Company", "required"], ["location", "Location"], ["start_date", "Start"], ["end_date", "End"], ["is_current", "I work here now", "check"], ["highlights", "What you did, one per line", "area"]]} />
      <Entries title="Education" one="school" items={cv.education} onChange={set("education")} blank={{ institution: "" }}
        fields={[["institution", "Institution", "required"], ["qualification", "Qualification"], ["start_date", "Start"], ["end_date", "End"], ["grade", "Grade"]]} />
      <Entries title="Projects" one="project" items={cv.projects} onChange={set("projects")} blank={{ name: "" }}
        fields={[["name", "Name", "required"], ["link", "Link"], ["description", "Description", "area"]]} />
      <section className="panel"><h2>Extras</h2><div className="form-grid">
        {area("certifications", "Certifications", "One per line.")}{text("languages", "Languages", { hint: "Separate with commas." })}
      </div></section>
      <div className="row bar"><TaskButton task="save-cv" type="submit" className="primary" busyLabel="Saving…">{profile.confirmed_at ? "Save details" : "Save and confirm"}</TaskButton>
        <span className="muted">Saving confirms these details are true.</span></div>
    </form>
  );
}

function Entries({ title, one, items, onChange, fields, blank }) {
  const set = (i, key, value) => onChange(items.map((x, n) => (n === i ? { ...x, [key]: value } : x)));
  return (
    <section className="panel">
      <div className="section-head"><h2>{title}</h2><button type="button" onClick={() => onChange([...items, { ...blank }])}>Add {one}</button></div>
      {!items.length && <p className="muted">None listed.</p>}
      {items.map((item, i) => (
        <fieldset key={i} className="entry">
          <legend className="sr">{title} {i + 1}</legend>
          <div className="form-grid">
            {fields.map(([key, label, type]) => type === "check"
              ? <label key={key} className="check"><input type="checkbox" checked={Boolean(item[key])} onChange={(e) => set(i, key, e.target.checked)} /> {label}</label>
              : <Field key={key} label={label} wide={type === "area"}>{type === "area"
                ? <textarea rows={4} value={item[key] || ""} onChange={(e) => set(i, key, e.target.value)} />
                : <input required={type === "required"} value={item[key] || ""} onChange={(e) => set(i, key, e.target.value)} />}</Field>)}
          </div>
          <button type="button" className="quiet" onClick={() => onChange(items.filter((_, n) => n !== i))}>Remove this {one}</button>
        </fieldset>
      ))}
    </section>
  );
}

function Preferences() {
  const { profile, run, refresh } = useScout();
  const p = profile.preferences;
  const [f, setF] = useState({
    target_roles: p.target_roles.join(", "), locations: p.locations.join(", "), remote: p.remote == null ? "" : String(p.remote),
    min_salary: p.min_salary ?? "", salary_currency: p.salary_currency || "NGN", notes: p.notes || "",
    excluded_industries: p.excluded_industries.join(", "), availability: p.availability || "", work_authorization: p.work_authorization || "",
    journey: p.journey || "", voice_sample: p.voice_sample || "",
  });
  const [types, setTypes] = useState(p.job_types);
  const on = (key) => ({ value: f[key], onChange: (e) => setF({ ...f, [key]: e.target.value }) });
  const save = (e) => {
    e.preventDefault();
    run("save-prefs", async () => {
      const salary = f.min_salary === "" ? null : Number(f.min_salary);
      await api(`/profiles/${profile.id}/preferences`, { method: "PUT", json: {
        ...p, target_roles: splitList(f.target_roles), locations: splitList(f.locations), remote: f.remote === "" ? null : f.remote === "true",
        min_salary: salary, salary_currency: salary == null ? null : f.salary_currency.trim() || null, notes: f.notes.trim() || null,
        job_types: types, excluded_industries: splitList(f.excluded_industries), availability: f.availability.trim() || null,
        work_authorization: f.work_authorization.trim() || null, journey: f.journey.trim() || null, voice_sample: f.voice_sample.trim() || null,
      } });
      await refresh();
    }, "Saved.");
  };
  return (
    <form onSubmit={save}>
      <section className="panel"><h2>What you want</h2><div className="form-grid">
        <Field wide label="Roles you want" hint="Separate with commas."><input placeholder="Backend Engineer, Python Developer" {...on("target_roles")} /></Field>
        <Field label="Locations" hint="Separate with commas."><input placeholder="Lagos, Abuja" {...on("locations")} /></Field>
        <Field label="Remote work"><select {...on("remote")}><option value="">No preference</option><option value="true">Yes, I'd like remote</option><option value="false">No remote jobs</option></select></Field>
        <Field label="Lowest salary (optional)"><input type="number" min="0" step="1" {...on("min_salary")} /></Field>
        <Field label="Currency"><input maxLength={10} {...on("salary_currency")} /></Field>
        <fieldset className="wide"><legend className="label">Type of work</legend><div className="row">
          {JOB_TYPES.map((t) => <label key={t} className="check"><input type="checkbox" checked={types.includes(t)} onChange={() => setTypes(types.includes(t) ? types.filter((x) => x !== t) : [...types, t])} /> {t}</label>)}
        </div></fieldset>
        <Field label="Industries to avoid" hint="Separate with commas."><input {...on("excluded_industries")} /></Field>
        <Field label="When you can start"><input maxLength={200} placeholder="June 2027" {...on("availability")} /></Field>
        <Field label="Work authorization"><input maxLength={200} placeholder="Nigerian citizen" {...on("work_authorization")} /></Field>
        <Field wide label="Anything else"><textarea rows={2} maxLength={2000} {...on("notes")} /></Field>
      </div></section>
      <section className="panel"><h2>Your story</h2><div className="form-grid">
        <Field wide label="Your path so far" hint="What you focus on, how you got here and what you're proud of. Scout may use this as fact, so keep it true."><textarea rows={6} maxLength={4000} {...on("journey")} /></Field>
        <Field wide label="Something you've written (optional)" hint="An email or a few paragraphs. Scout matches your tone and takes no facts from it."><textarea rows={5} maxLength={4000} {...on("voice_sample")} /></Field>
      </div></section>
      <div className="row bar"><TaskButton task="save-prefs" type="submit" className="primary" busyLabel="Saving…">Save</TaskButton></div>
    </form>
  );
}

function Portfolio() {
  const { profile, run, refresh, confirm } = useScout();
  const [github, setGithub] = useState("");
  const [urls, setUrls] = useState("");
  const [sources, setSources] = useState([]);
  const read = () => run("portfolio", async () => {
    const r = await api(`/profiles/${profile.id}/portfolio`, { method: "POST", json: { github_username: github.trim() || null, urls: lines(urls) } });
    setSources(r.sources);
    await refresh();
    return r;
  }, (r) => `${plural(r.profile.portfolio.length, "project")} found.`);
  const remove = async (index) => {
    if (!await confirm("Remove this project?", "Scout will stop using it in your CVs and emails.", "Remove")) return;
    run("portfolio", async () => {
      await api(`/profiles/${profile.id}/portfolio`, { method: "PUT", json: profile.portfolio.filter((_, i) => i !== index) });
      await refresh();
    }, "Project removed.");
  };
  return (
    <>
      <section className="panel">
        <p>Scout reads your GitHub and websites for projects it can mention. Links on your CV are included. Reading again replaces the list below.</p>
        <div className="form-grid">
          <Field label="GitHub username (optional)"><input value={github} onChange={(e) => setGithub(e.target.value)} /></Field>
          <Field label="Other websites (optional)" hint="One per line."><textarea rows={2} value={urls} onChange={(e) => setUrls(e.target.value)} /></Field>
        </div>
        <TaskButton task="portfolio" className="primary" busyLabel="Reading…" onClick={read}>Read my portfolio</TaskButton>
        {sources.length > 0 && <ul>{sources.map((s) => <li key={s.source}>{s.source}: {s.ok ? s.detail : <strong>Couldn't be read. {s.detail}</strong>}</li>)}</ul>}
      </section>
      {!profile.portfolio.length ? <Empty title="No projects yet" /> : (
        <ul className="cards">{profile.portfolio.map((item, i) => (
          <li key={item.url + i} className="card">
            <h3>{item.name}</h3>{item.description && <p>{item.description}</p>}
            {item.technologies.length > 0 && <p className="muted">{item.technologies.join(", ")}</p>}
            <div className="card-foot"><External href={item.url}>Open</External><button type="button" className="quiet" onClick={() => remove(i)}>Remove</button></div>
          </li>
        ))}</ul>
      )}
    </>
  );
}
