import { useEffect, useRef, useState } from "react";
import { api, day } from "./api.js";
import { useScout } from "./context.js";

// A file kept to attach to emails ("resume" or "siwes-letter"): undefined while loading, null if there is none.
export function useUploadedFile(path) {
  const { profileId, read } = useScout();
  const [file, setFile] = useState(undefined);
  useEffect(() => { read(`/profiles/${profileId}/${path}`).then(setFile); }, [profileId, path]);
  return [file, setFile];
}

export default function UploadedFile({ path, state: [saved, setSaved], label, name, accept, hint }) {
  const { profileId, run, refresh, busy, confirm } = useScout();
  const input = useRef(null);
  const url = `/profiles/${profileId}/${path}`;
  const upload = (file) => file && run(path, async () => {
    setSaved(await api(`${url}?filename=${encodeURIComponent(file.name)}`, { method: "PUT", body: file, type: file.type || "application/octet-stream" }));
    await refresh();
  }, `Your ${name} is saved.`);
  const remove = async () => {
    if (!await confirm(`Remove your ${name}?`, "Scout also takes it off emails that haven't been sent. Those need approving again.", "Remove")) return;
    run(path, async () => { await api(url, { method: "DELETE" }); setSaved(null); await refresh(); }, `Your ${name} is removed.`);
  };
  const working = busy[path];
  return (
    <div className="field wide">
      <span className="label" id={`${path}-label`}>{label}</span>
      {saved && <p>{saved.filename} <span className="muted">Added {day(saved.created_at)}</span></p>}
      <div className="row" role="group" aria-labelledby={`${path}-label`}>
        <input ref={input} type="file" hidden accept={accept} onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} />
        <button type="button" disabled={working} onClick={() => input.current.click()}>{working ? "Saving…" : `${saved ? "Replace" : "Upload"} ${name}`}</button>
        {saved && <><a className="button" href={`${url}/file`} download>Download</a><button type="button" disabled={working} onClick={remove}>Remove</button></>}
      </div>
      <span className="hint">{hint}</span>
    </div>
  );
}
