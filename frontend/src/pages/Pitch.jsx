import { useState } from "react";
import { api } from "../api.js";
import { useScout } from "../context.js";
import UploadedFile, { useUploadedFile } from "../UploadedFile.jsx";
import { ButtonLink, Field, Note, Page, TaskButton } from "../ui.jsx";

const MAX = 8000;

// Shown where emails are written, until there's a pitch to write them from.
export const NoPitchNote = () => (
  <Note><div className="section-head"><div><strong>Pitch yourself first.</strong> Tell Scout what you've built or run, and your emails will sound like you instead of a template.</div>
    <ButtonLink href="#/pitch">Pitch yourself</ButtonLink></div></Note>
);

export default function Pitch() {
  const { profile, run, refresh } = useScout();
  const p = profile.preferences;
  const [f, setF] = useState({ journey: p.journey || "", linkedin_text: p.linkedin_text || "", resume_link: p.resume_link || "", voice_sample: p.voice_sample || "",
    post1: p.linkedin_posts[0] || "", post2: p.linkedin_posts[1] || "" });
  const resume = useUploadedFile("resume");
  const has = [["Your pitch", f.journey], ["Resume", resume[0] || f.resume_link], ["LinkedIn profile", f.linkedin_text], ["LinkedIn posts", f.post1 || f.post2],
    ["An email you like", f.voice_sample], ["Portfolio", profile.portfolio.length]].map(([name, v]) => [name, Boolean(typeof v === "string" ? v.trim() : v)]);
  const missing = has.filter(([, ok]) => !ok).map(([name]) => name);
  const on = (key) => ({ value: f[key], onChange: (e) => setF({ ...f, [key]: e.target.value }) });
  const save = (e) => {
    e.preventDefault();
    run("save-pitch", async () => {
      const link = f.resume_link.trim();
      await api(`/profiles/${profile.id}/preferences`, { method: "PUT", json: { ...p,
        journey: f.journey.trim() || null, linkedin_text: f.linkedin_text.trim() || null, voice_sample: f.voice_sample.trim() || null,
        linkedin_posts: [f.post1, f.post2].map((x) => x.trim()).filter(Boolean),
        resume_link: link ? (/^https?:\/\//i.test(link) ? link : `https://${link}`) : null } });
      await refresh();
    }, "Pitch saved. Scout will use it from now on.");
  };
  return (
    <Page title="Pitch yourself" intro="Tell Scout what your CV can't. It uses this in every email, cover letter and CV it writes for you.">
      <Note><strong>All of this is optional, but emails are better with it.</strong> The more Scout knows, the more your emails sound like you.
        <div className="muted" role="status">{missing.length ? `${has.length - missing.length} of ${has.length} added. Still to add: ${missing.join(", ")}.` : "You've added everything."}</div></Note>
      <form onSubmit={save}>
        <section className="panel"><h2>Your pitch</h2>
          <p>Write it the way you'd tell a friend. Good things to cover:</p>
          <ul>
            <li>What you're best at, and how long you've been doing it</li>
            <li>Something you've built or run: a business, product, project or community</li>
            <li>What came of it, with real numbers: sales, users, time saved, awards, programmes that accepted you</li>
            <li>What you learned, and what it led you to do next</li>
            <li>What you're working on now</li>
          </ul>
          <Field wide label="About you and what you've done (optional, helps most)" hint={`Scout may state anything here as fact, so keep it true. ${f.journey.length} of ${MAX} characters.`}>
            <textarea rows={14} maxLength={MAX} placeholder="I started a… It grew to… That led me to…" {...on("journey")} /></Field>
        </section>
        <section className="panel"><h2>Your resume</h2><p>Upload the file, give a link, or both. Once there's a file, Scout tailors your CV to each job or company you email and attaches that version.</p><div className="form-grid">
          <UploadedFile path="resume" state={resume} name="resume" label="Resume file (recommended)" accept=".pdf,.docx"
            hint="PDF or Word. If Scout can't tailor your CV for an email, it attaches this file as it is and tells you. You can download the tailored version, or swap or remove it, before you approve the email." />
          <Field wide label="Link to your resume (optional)" hint="Used in emails with no resume or CV attached. Make sure anyone with the link can open it."><input maxLength={490} placeholder="https://drive.google.com/…" {...on("resume_link")} /></Field>
        </div></section>
        <section className="panel"><h2>Your LinkedIn</h2><p>LinkedIn doesn't let Scout read your profile, so paste from it here.</p><div className="form-grid">
          <Field wide label="Your About and Experience sections (optional)" hint="Scout may use this as fact."><textarea rows={6} maxLength={MAX} {...on("linkedin_text")} /></Field>
          <Field label="A post you wrote (optional)" hint="Posts show Scout how you sound and what you care about. Choose ones about your work."><textarea rows={8} maxLength={3000} {...on("post1")} /></Field>
          <Field label="Another post (optional)" hint="Scout may use facts from your posts too."><textarea rows={8} maxLength={3000} {...on("post2")} /></Field>
        </div></section>
        <section className="panel"><h2>Your voice</h2><div className="form-grid">
          <Field wide label="An email you've written and like (optional)" hint="Scout matches how you sound and takes no facts from it."><textarea rows={6} maxLength={4000} {...on("voice_sample")} /></Field>
        </div>
          <p className="muted">Scout also uses your GitHub and websites. <a href="#/profile/portfolio">{profile.portfolio.length ? "See what it found" : "Add them under Portfolio"}</a></p>
        </section>
        <div className="row bar"><TaskButton task="save-pitch" type="submit" className="primary" busyLabel="Saving…">Save my pitch</TaskButton></div>
      </form>
    </Page>
  );
}
