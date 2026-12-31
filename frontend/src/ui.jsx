import { useEffect, useRef } from "react";
import { isWeb } from "./api.js";
import { useScout } from "./context.js";

export function Page({ title, intro, actions, children }) {
  return (
    <>
      <header className="page-head">
        <div>
          <h1>{title}</h1>
          {intro && <p className="intro">{intro}</p>}
        </div>
        {actions && <div className="row">{actions}</div>}
      </header>
      {children}
    </>
  );
}

// A button for work that takes a while. `task` names the job, so it stays busy even if you change page.
export function TaskButton({ task, busyLabel = "Working…", onClick, children, disabled, ...rest }) {
  const { busy } = useScout();
  const working = Boolean(busy[task]);
  return (
    <button type="button" {...rest} disabled={working || disabled} aria-busy={working} onClick={onClick}>
      {working ? <><span className="spinner" aria-hidden="true" />{busyLabel}</> : children}
    </button>
  );
}

export const Field = ({ label, hint, wide, children }) => (
  <label className={"field" + (wide ? " wide" : "")}>
    <span className="label">{label}</span>
    {children}
    {hint && <span className="hint">{hint}</span>}
  </label>
);

export const Note = ({ strong, children }) => <div className={"note" + (strong ? " strong" : "")}>{children}</div>;

export const Empty = ({ title, children }) => (
  <div className="empty"><strong>{title}</strong>{children && <div>{children}</div>}</div>
);

export const Loading = () => <div className="empty" role="status"><span className="spinner" />Loading…</div>;

export const Badge = ({ tone = "outline", children }) => <span className={`badge ${tone}`}>{children}</span>;

export const External = ({ href, children }) =>
  isWeb(href) ? <a href={href} target="_blank" rel="noreferrer">{children}</a> : null;

// Openings that mention placements or internships.
export const StudentBadge = ({ job }) => {
  const text = `${job.title} ${job.description}`;
  if (/\bsiwes\b|industrial (training|attachment)/i.test(text)) return <Badge tone="light">Mentions SIWES</Badge>;
  return /\bintern(ship)?s?\b/i.test(job.title) ? <Badge tone="light">Internship</Badge> : null;
};

const STAGE_TONE = {
  found: "outline", matched: "outline", started: "light", email_drafted: "light", email_approved: "mid",
  email_sent: "dark", applied: "dark", replied: "dark", interview: "dark", offer: "dark",
  failed: "dashed", skipped: "dashed", rejected: "muted", no_response: "muted", withdrawn: "muted",
};
export const StageBadge = ({ row }) => <Badge tone={STAGE_TONE[row.stage]}>{row.stage_label}</Badge>;

export const Downloads = ({ kind, id }) => {
  const base = kind === "cv" ? `/tailored-cvs/${id}` : `/cover-letters/${id}`;
  return (
    <span className="downloads">
      {[["pdf", "PDF"], ["docx", "Word"], ["tex", "LaTeX"]].map(([ext, name]) => (
        <a key={ext} href={`${base}/${ext}`} aria-label={`Download ${kind === "cv" ? "CV" : "cover letter"} as ${name}`}>{name}</a>
      ))}
    </span>
  );
};

export const Removed = ({ items }) =>
  items.length > 0 && (
    <details>
      <summary>{items.length} removed by the fact-check</summary>
      <ul>{items.map((r, i) => <li key={i}><q>{r.text}</q> <span className="muted">{r.reason}</span></li>)}</ul>
    </details>
  );

export function ConfirmDialog({ request, onClose }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return (
    <dialog ref={ref} aria-labelledby="confirm-title" onCancel={(e) => { e.preventDefault(); onClose(false); }}>
      <h2 id="confirm-title">{request.title}</h2>
      <p>{request.text}</p>
      <div className="row end">
        <button type="button" onClick={() => onClose(false)}>Cancel</button>
        <button type="button" className="primary" onClick={() => onClose(true)}>{request.action}</button>
      </div>
    </dialog>
  );
}
