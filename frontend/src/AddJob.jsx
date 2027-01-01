import { useState } from "react";
import { go } from "./App.jsx";
import { api } from "./api.js";
import { useScout } from "./context.js";
import { ButtonLink, TaskButton } from "./ui.jsx";

export default function AddJob() {
  const { profile, run, refresh, hasCv } = useScout();
  const [value, setValue] = useState("");
  const link = /^(https?:\/\/|www\.)\S+$/i.test(value.trim());
  const add = (e) => {
    e.preventDefault();
    run("add-job", async () => {
      await api(`/profiles/${profile.id}/jobs`, { method: "POST", json: link ? { url: value.trim() } : { text: value } });
      setValue("");
      await refresh();
      go("applications");
    }, "Job added to your applications.");
  };
  return (
    <details className="panel add-job">
      <summary>Found a job yourself? Add it</summary>
      <p className="muted">Put the job posting here, not an email address. If the posting says where to send applications, Scout picks up the address. You can also type it in when you check the email.</p>
      <form onSubmit={add}>
        <label className="field"><span className="label">Link to the posting, or its full text</span>
          <textarea rows={4} required value={value} onChange={(e) => setValue(e.target.value)} />
          <span className="hint">LinkedIn and some job boards block links. If so, paste the text.</span></label>
        <TaskButton task="add-job" type="submit" className="primary start" busyLabel="Reading it…" disabled={!value.trim() || (hasCv && !profile.confirmed_at)}>Add job</TaskButton>
      </form>
      <div className="row"><span>Only have an email address?</span><ButtonLink href="#/write">Email a company</ButtonLink></div>
    </details>
  );
}
