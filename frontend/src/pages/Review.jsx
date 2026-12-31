import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useScout } from "../context.js";
import CvCompare from "../CvCompare.jsx";
import { ButtonLink, Downloads, External, FindCompany, Loading, Note, Page, Posting, StageBadge, TaskButton } from "../ui.jsx";
import { Editor } from "./Emails.jsx";

// Everything behind one email on one screen: the job, the CV beside your own wording, the contact and the email.
export default function Review({ id }) {
  const { profileId, tracker, status, run, refresh } = useScout();
  const [email, setEmail] = useState(null);
  const [job, setJob] = useState(null);
  const [cv, setCv] = useState(null);
  const [error, setError] = useState(null);
  const row = email && tracker.rows.find((r) => r.target === email.target);
  const cvId = email?.tailored_cv_id || row?.tailored_cv_id;

  const load = () => api(`/outreach/${id}`).then(setEmail, (e) => setError(e.message));
  useEffect(() => { load(); }, [id, status]);
  useEffect(() => {
    if (email?.job_id != null) api(`/jobs/${email.job_id}`).then(setJob, () => {});
  }, [email?.job_id]);
  useEffect(() => {
    if (cvId) api(`/tailored-cvs/${cvId}`).then(setCv, () => {});
  }, [cvId]);

  if (error) return <Page title="Review"><Note strong>{error}</Note><div><ButtonLink href="#/emails">Back to emails</ButtonLink></div></Page>;
  if (!email) return <Loading />;
  const tailor = () => run(`cv-${email.target}`, async () => {
    await api(`/profiles/${profileId}/tailored-cvs`, { method: "POST", json: email.job_id != null ? { job_id: email.job_id } : { company_id: email.company_id } });
    await refresh();
  }, "CV tailored.");
  return (
    <Page title={email.company || "Unknown company"} intro={[email.job_title, "Check each part, then approve the email."].filter(Boolean).join(". ")}
      actions={<ButtonLink href="#/emails">All emails</ButtonLink>}>
      <section className="panel">
        <div className="section-head"><h2>The job</h2>
          <div className="row">{row && <StageBadge row={row} />}<External button href={email.job_url}>{job ? "Open posting" : "Open website"}</External></div></div>
        {job ? <>
          <p className="muted">{[job.location, job.remote && !/remote/i.test(job.location || "") && "Remote", job.employment_type, job.salary, row?.match_score != null && `Match ${row.match_score} of 100`].filter(Boolean).join(" · ")}</p>
          <details><summary>Job description</summary><Posting text={job.description} /></details>
        </> : <p className="muted">There's no posting. This email asks whether they have an opening.</p>}
        {(job || !email.job_url) && <p><FindCompany name={email.company} /></p>}
      </section>
      <section className="panel">
        <div className="section-head"><h2>Your tailored CV</h2>
          {cv ? <div className="row"><Downloads kind="cv" id={cv.id} /></div>
            : <TaskButton task={`cv-${email.target}`} busyLabel="Tailoring…" onClick={tailor}>Tailor my CV</TaskButton>}</div>
        {cv ? <><CvCompare doc={cv} />{!email.tailored_cv_id && <p className="muted">It isn't attached to this email. Use Attach tailored CV below if you want to send it.</p>}</>
          : <p className="muted">No tailored CV for this yet.</p>}
      </section>
      <section className="panel"><h2>The email</h2><Editor key={email.id + email.updated_at} email={email} reload={load} full /></section>
    </Page>
  );
}
