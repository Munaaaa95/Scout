import { useRef, useState } from "react";
import { useScout } from "./context.js";

export default function UploadCv({ onDone }) {
  const { uploadCv, busy } = useScout();
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const working = busy["upload-cv"];
  const send = async (file) => {
    if (!file || working) return;
    if (await uploadCv(file)) onDone?.();
  };
  return (
    <div className={"drop" + (over ? " over" : "")}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]); }}>
      <input ref={input} type="file" hidden accept=".pdf,.docx,.txt" aria-label="CV file"
        onChange={(e) => { send(e.target.files[0]); e.target.value = ""; }} />
      <button type="button" className="primary" disabled={working} onClick={() => input.current.click()}>
        {working ? <><span className="spinner" />Reading your CV…</> : "Upload your CV"}
      </button>
      <span className="muted">or drop it here. PDF, Word or text. Its text is sent to Gemini to read.</span>
    </div>
  );
}
