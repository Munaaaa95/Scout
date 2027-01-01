import { useState } from "react";
import { api, plural, splitList, when } from "./api.js";
import { useScout } from "./context.js";
import { TaskButton } from "./ui.jsx";

export const JOB_TYPES = ["Full-time jobs", "Internships", "SIWES", "Contract work"];

// Scout's own search of the job market: job boards, then the web, then scoring.
const STUDENT = ["Internships", "SIWES"];
export const wantsStudent = (types) => types.some((t) => STUDENT.includes(t));

// onTypes: told when the kinds of work ticked here change.
export default function SearchPanel({ onTypes }) {
  const { profile, run, refresh, discovery, hasCv } = useScout();
  const unconfirmed = hasCv && !profile.confirmed_at;
  const p = profile.preferences;
  const [roles, setRoles] = useState((p.target_roles.length ? p.target_roles : [profile.profile.headline].filter(Boolean)).join(", "));
  const [places, setPlaces] = useState(p.locations.join(", ") || profile.profile.location || "");
  const [types, setTypes] = useState(p.job_types);
  const running = discovery?.status === "running";
  const studentOnly = types.length > 0 && types.every((t) => STUDENT.includes(t));
  const toggle = (t) => {
    const next = types.includes(t) ? types.filter((x) => x !== t) : [...types, t];
    setTypes(next);
    onTypes?.(next, !types.includes(t) && STUDENT.includes(t));
  };

  const search = (e) => {
    e.preventDefault();
    run("discovery", async () => {
      const wanted = { target_roles: splitList(roles), locations: splitList(places), job_types: types };
      if (Object.keys(wanted).some((k) => JSON.stringify(wanted[k]) !== JSON.stringify(p[k])))
        await api(`/profiles/${profile.id}/preferences`, { method: "PUT", json: { ...p, ...wanted } });
      await api(`/profiles/${profile.id}/discovery`, { method: "POST" });
      await refresh();
    });
  };

  return (
    <section className="hero" aria-labelledby="search-title">
      <h2 id="search-title">Let Scout search the job market for you</h2>
      <p>It checks Nigerian job boards, company career pages, remote jobs open to Nigeria and the web, then scores what it finds against your CV.{!hasCv && <> Until you <a href="#/profile">add one</a>, what it finds is listed under All jobs without scores.</>}</p>
      {running ? (
        <div className="progress" role="status">
          <span className="spinner" aria-hidden="true" />
          <div><strong>{discovery.step}</strong><div className="soft">{discovery.result.matches > 0 ? `${plural(discovery.result.matches, "job")} that fit you so far, ready to look at in Find jobs.` : !hasCv ? "What it finds appears in Find jobs, under All jobs." : "Jobs that fit you appear in Find jobs as they're scored."} You can use other pages meanwhile.</div></div>
        </div>
      ) : (
        <form onSubmit={search}>
          <div className="form-grid">
            <label className="field"><span className="label">{studentOnly ? "Area you're interested in (optional)" : "Roles you want *"}</span>
              <input required={!studentOnly} value={roles} placeholder="Backend Engineer, Data Analyst" onChange={(e) => setRoles(e.target.value)} /></label>
            <label className="field"><span className="label">Where</span>
              <input value={places} placeholder="Lagos, Abuja" onChange={(e) => setPlaces(e.target.value)} /></label>
          </div>
          <fieldset className="chips">
            <legend className="sr">Type of work</legend>
            {JOB_TYPES.map((t) => <label key={t}><input type="checkbox" checked={types.includes(t)} onChange={() => toggle(t)} /><span>{t}</span></label>)}
          </fieldset>
          {studentOnly && <p>Companies rarely name a position for SIWES or internships, so Scout shows every opening it finds, in any field.</p>}
          <div className="row">
            <TaskButton task="discovery" type="submit" className="invert" busyLabel="Starting…" disabled={unconfirmed}>Search the job market</TaskButton>
            {unconfirmed && <span><a href="#/profile">Confirm your CV details</a> first.</span>}
          </div>
        </form>
      )}
      {discovery && !running && <Outcome run={discovery} scored={hasCv} />}
    </section>
  );
}

function Outcome({ run, scored }) {
  const r = run.result;
  return (
    <div className="soft last-search">
      <p>{run.status === "failed" ? run.step : `Last search ${when(run.finished_at)}: ${plural(r.board_jobs, "new job")} from job boards, ${r.remote_jobs} remote, ${r.web_jobs} from the web, ${plural(r.companies, "company", "companies")} to contact.${scored ? ` ${plural(r.matches, "job")} fit you.` : ""}`}</p>
      {r.problems.length > 0 && <details><summary>{plural(r.problems.length, "problem")}</summary><ul>{r.problems.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
    </div>
  );
}
