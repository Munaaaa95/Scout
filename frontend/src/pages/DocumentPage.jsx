import { useEffect, useState } from "react";
import { api, when } from "../api.js";
import { useScout } from "../context.js";
import CvCompare from "../CvCompare.jsx";
import { Basis, ButtonLink, Downloads, Loading, Note, Page, Removed, TaskButton } from "../ui.jsx";

export default function DocumentPage({ kind, id }) {
  const [doc, setDoc] = useState(null);
  const [error, setError] = useState(null);
  const path = kind === "cv" ? `/tailored-cvs/${id}` : `/cover-letters/${id}`;
  useEffect(() => {
    let live = true;
    api(path).then((d) => live && setDoc(d), (e) => live && setError(e.message));
    return () => { live = false; };
  }, [path]);
  if (error) return <Page title="Document"><Note strong>{error}</Note><div><ButtonLink href="#/applications">Back to applications</ButtonLink></div></Page>;
  if (!doc) return <Loading />;
  return (
    <Page title={kind === "cv" ? "Tailored CV" : "Cover letter"}
      intro={[doc.job_title || doc.title, doc.company, when(doc.created_at)].filter(Boolean).join(" · ")}
      actions={<Downloads kind={kind} id={id} />}>
      {doc.report.warnings.length > 0 && <Note strong><strong>Worth checking</strong><ul>{doc.report.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></Note>}
      {kind === "cv" ? <Cv doc={doc} /> : <Letter key={doc.id} doc={doc} path={path} onSaved={setDoc} />}
      <div><ButtonLink href="#/applications">Back to applications</ButtonLink></div>
    </Page>
  );
}

function Cv({ doc }) {
  const { cv, report } = doc;
  const [view, setView] = useState("cv");
  return (
    <>
      <div className="tabs" role="group" aria-label="View">
        <button type="button" aria-pressed={view === "cv"} onClick={() => setView("cv")}>The CV</button>
        <button type="button" aria-pressed={view === "compare"} onClick={() => setView("compare")}>Compare with my details</button>
      </div>
      {view === "compare" ? <section className="panel"><CvCompare doc={doc} /></section> : <>
      <article className="panel paper">
        <h2>{cv.full_name}</h2>
        {cv.headline && <p>{cv.headline}</p>}
        {cv.summary && <p>{cv.summary}</p>}
        {cv.skills.length > 0 && <><h3>Skills</h3><p>{cv.skills.join(", ")}</p></>}
        {cv.experience.length > 0 && <h3>Experience</h3>}
        {cv.experience.map((x, i) => (
          <div key={i}><p><strong>{x.title}</strong>, {x.company} <span className="muted">{[x.start_date, x.is_current ? "Present" : x.end_date].filter(Boolean).join(" to ")}</span></p>
            <ul>{x.highlights.map((h, n) => <li key={n}>{h}</li>)}</ul></div>
        ))}
        {cv.projects.length > 0 && <><h3>Projects</h3><ul>{cv.projects.map((p, i) => <li key={i}><strong>{p.name}</strong> {p.description}</li>)}</ul></>}
      </article>
      <p className="muted">This shows the main sections. Download it to see the full layout.</p>
      </>}
      {report.keywords_covered?.length + report.keywords_missing?.length > 0 && (
        <section className="panel">
          <h2>Keywords from the posting</h2>
          {report.keywords_covered.length > 0 && <p><strong>On your CV:</strong> {report.keywords_covered.join(", ")}</p>}
          {report.keywords_missing.length > 0 && <p><strong>Not on your CV:</strong> {report.keywords_missing.join(", ")}. <span className="muted">Scout doesn't add these. If you do have one, <a href="#/profile">add it to your details</a> and tailor again.</span></p>}
        </section>
      )}
      {report.corrections.length > 0 && (
        <details open><summary>{report.corrections.length} fact-check corrections</summary>
          <ul>{report.corrections.map((c, i) => <li key={i}><strong>{c.section}</strong>: <q>{c.rejected}</q> {c.reason} <span className="muted">{c.action}</span></li>)}</ul></details>
      )}
      {report.dropped_skills.length > 0 && <p className="muted">Skills left out because they aren't on your CV: {report.dropped_skills.join(", ")}</p>}
    </>
  );
}

function Letter({ doc, path, onSaved }) {
  const { run, read } = useScout();
  const [versions, setVersions] = useState([]);
  useEffect(() => { read(`${path}/versions`).then((v) => v && setVersions(v)); }, [doc]);
  const [greeting, setGreeting] = useState(doc.letter.greeting);
  const [text, setText] = useState(doc.letter.paragraphs.join("\n\n"));
  const edited = greeting !== doc.letter.greeting || text !== doc.letter.paragraphs.join("\n\n");
  const save = () => run("save-letter", async () => {
    const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
    const saved = await api(path, { method: "PUT", json: { greeting, paragraphs } });
    setGreeting(saved.letter.greeting); setText(saved.letter.paragraphs.join("\n\n"));
    onSaved(saved);
  }, "Letter saved.");
  return (
    <>
      <section className="panel">
        <label className="field"><span className="label">Greeting</span><input value={greeting} onChange={(e) => setGreeting(e.target.value)} /></label>
        <label className="field"><span className="label">Letter</span><textarea rows={18} value={text} onChange={(e) => setText(e.target.value)} /><span className="hint">Leave a blank line between paragraphs. Your own edits aren't fact-checked.</span></label>
        <TaskButton task="save-letter" className="primary" busyLabel="Saving…" disabled={!edited || !text.trim()} onClick={save}>Save letter</TaskButton>
        {edited && <span className="muted"> Save before downloading to include your changes.</span>}
      </section>
      <Basis items={doc.report.basis} />
      <Removed items={doc.report.removed} />
      {versions.length > 0 && <details><summary>Earlier versions ({versions.length})</summary>
        {versions.map((v, i) => <div key={i} className="version"><p className="muted">Replaced {when(v.replaced_at)}</p><p className="prose">{[v.letter.greeting, ...v.letter.paragraphs].join("\n\n")}</p>
          <button type="button" onClick={() => { setGreeting(v.letter.greeting); setText(v.letter.paragraphs.join("\n\n")); }}>Use this wording</button></div>)}</details>}
    </>
  );
}
