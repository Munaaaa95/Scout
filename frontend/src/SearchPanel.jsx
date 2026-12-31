import { useState } from "react";
import { api, plural, splitList, when } from "./api.js";
import { useScout } from "./context.js";
import { TaskButton } from "./ui.jsx";

export const JOB_TYPES = ["Full-time jobs", "Internships", "SIWES", "Contract work"];

// Scout's own search of the job market: job boards, then the web, then scoring.
export default function SearchPanel() {
  const { profile, run, refresh, discovery } = useScout();
  const p = profile.preferences;
  const [roles, setRoles] = useState((p.target_roles.length ? p.target_roles : [profile.profile.headline].filter(Boolean)).join(", "));
  const [places, setPlaces] = useState(p.locations.join(", ") || profile.profile.location || "");
  const [types, setTypes] = useState(p.job_types);
  const running = discovery?.status === "running";
  const toggle = (t) => setTypes(types.includes(t) ? types.filter((x) => x !== t) : [...types, t]);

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
      <p>It checks Nigerian job boards, company career pages, remote jobs open to Nigeria and the web, then scores what it finds against your CV.</p>
      {running ? (
        <div className="progress" role="status">
          <span className="spinner" aria-hidden="true" />
          <div><strong>{discovery.step}</strong><div className="soft">This takes a few minutes. You can use other pages while it runs.</div></div>
        </div>
      ) : (
        <form onSubmit={search}>
          <div className="form-grid">
            <label className="field"><span className="label">Roles you want</span>
              <input required value={roles} placeholder="Backend Engineer, Data Analyst" onChange={(e) => setRoles(e.target.value)} /></label>
            <label className="field"><span className="label">Where</span>
              <input value={places} placeholder="Lagos, Abuja" onChange={(e) => setPlaces(e.target.value)} /></label>
          </div>
          <fieldset className="chips">
            <legend className="sr">Type of work</legend>
            {JOB_TYPES.map((t) => <label key={t}><input type="checkbox" checked={types.includes(t)} onChange={() => toggle(t)} /><span>{t}</span></label>)}
          </fieldset>
          <div className="row">
            <TaskButton task="discovery" type="submit" className="invert" busyLabel="Starting…" disabled={!profile.confirmed_at}>Search the job market</TaskButton>
            {!profile.confirmed_at && <span><a href="#/profile">Confirm your CV details</a> first.</span>}
          </div>
        </form>
      )}
      {discovery && !running && <Outcome run={discovery} />}
    </section>
  );
}

function Outcome({ run }) {
  const r = run.result;
  return (
    <div className="soft last-search">
      <p>{run.status === "failed" ? run.step : `Last search ${when(run.finished_at)}: ${plural(r.board_jobs, "new job")} from job boards, ${r.remote_jobs} remote, ${r.web_jobs} from the web, ${plural(r.companies, "company", "companies")} to contact. ${plural(r.matches, "job")} fit you.`}</p>
      {r.problems.length > 0 && <details><summary>{plural(r.problems.length, "problem")}</summary><ul>{r.problems.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
    </div>
  );
}
