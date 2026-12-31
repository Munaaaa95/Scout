import { go } from "./App.jsx";
import { api } from "./api.js";
import { useScout } from "./context.js";
import { TaskButton } from "./ui.jsx";

// Tailor a CV, write a letter or draft an email for one job ("job-12") or company ("company-3").
export default function TargetActions({ target, row, quietEmail }) {
  const { profileId, run, refresh } = useScout();
  const [kind, id] = target.split("-");
  const body = kind === "job" ? { job_id: +id } : { company_id: +id };
  const make = (what, path, done, after) => run(`${what}-${target}`, async () => {
    const made = await api(`/profiles/${profileId}/${path}`, { method: "POST", json: body });
    await refresh();
    after?.(made);
  }, done);
  const hasEmail = row?.outreach_id && row.email_status !== "discarded";
  return (
    <div className="row">
      <TaskButton task={`cv-${target}`} busyLabel="Tailoring…" onClick={() => make("cv", "tailored-cvs", "CV tailored. You can download it here.")}>
        {row?.tailored_cv_id ? "Tailor again" : "Tailor CV"}
      </TaskButton>
      <TaskButton task={`letter-${target}`} busyLabel="Writing…" onClick={() => make("letter", "cover-letters", "Cover letter written. Find it under Applications.")}>
        {row?.cover_letter_id ? "New letter" : "Cover letter"}
      </TaskButton>
      {hasEmail
        ? row.email_status === "draft"
          ? <button type="button" className="primary" onClick={() => go(`review/${row.outreach_id}`)}>Review and approve</button>
          : <button type="button" onClick={() => go(`emails/${row.outreach_id}`)}>View email</button>
        : <TaskButton task={`email-${target}`} busyLabel="Drafting…" className={quietEmail ? undefined : "primary"}
            onClick={() => make("email", "outreach", "Email ready.", (o) => go(o.status === "draft" ? `review/${o.id}` : `emails/${o.id}`))}>Draft email</TaskButton>}
    </div>
  );
}
