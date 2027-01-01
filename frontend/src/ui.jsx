import { cloneElement, useEffect, useRef } from "react";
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

// `required` marks the label and stops the form saving while the box is empty or only spaces.
export const Field = ({ label, hint, wide, required, children }) => (
  <label className={"field" + (wide ? " wide" : "")}>
    <span className="label">{label}{required && <span className="req" aria-hidden="true"> *</span>}</span>
    {required ? cloneElement(children, { required: true, ...(children.type === "input" ? { pattern: ".*\\S.*", title: `${label} is required` } : {}) }) : children}
    {hint && <span className="hint">{hint}</span>}
  </label>
);

export const RequiredKey = () => <p className="muted">Boxes marked <span className="req">*</span> must be filled in.</p>;

export const Note = ({ strong, children }) => <div className={"note" + (strong ? " strong" : "")}>{children}</div>;

export const Empty = ({ title, children }) => (
  <div className="empty"><strong>{title}</strong>{children && <div>{children}</div>}</div>
);

export const Loading = () => <div className="empty" role="status"><span className="spinner" />Loading…</div>;

export const Badge = ({ tone = "outline", children }) => <span className={`badge ${tone}`}>{children}</span>;

export const External = ({ href, button, primary, children }) =>
  isWeb(href) ? <a className={button || primary ? "button" + (primary ? " primary" : "") : undefined} href={href} target="_blank" rel="noreferrer">{children}</a> : null;

// Scout only knows the posting's address, so this looks the employer up rather than guessing at a site.
export const FindCompany = ({ name }) => name
  ? <External href={`https://www.google.com/search?q=${encodeURIComponent(`${name} official website`)}`}>Find {name}'s website</External> : null;

// A posting's text, with its links and email addresses made clickable.
export const Posting = ({ text }) => (
  <p className="prose">{text.split(/(https?:\/\/[^\s<>"')\]]*[^\s<>"')\].,;:]|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)/).map((part, i) =>
    i % 2 === 0 ? part : isWeb(part) ? <External key={i} href={part}>{part}</External> : <a key={i} href={`mailto:${part}`}>{part}</a>)}</p>
);

// A link that looks and sits like the buttons around it.
export const ButtonLink = ({ href, primary, children, ...rest }) => <a className={"button" + (primary ? " primary" : "")} href={href} {...rest}>{children}</a>;

// The stable id of one of your achievements, such as exp1-a2.
export const FactId = ({ children }) => <code className="fact-id">{children}</code>;

const CONTACT = { valid: ["dark", "Looks right"], risky: ["mid", "Check it"], invalid: ["dashed", "Can't receive email"], unknown: ["outline", "Not checked"] };
export const ContactCheck = ({ contact }) => contact && (
  <div className="contact-check"><Badge tone={CONTACT[contact.status][0]}>{CONTACT[contact.status][1]}</Badge>
    <span>{contact.detail} <span className="muted">Confidence {contact.confidence} of 100.</span></span></div>
);

// What each sentence relies on, from the fact-check.
export const Basis = ({ items }) => items?.length > 0 && (
  <details>
    <summary>What each sentence relies on</summary>
    <ul className="basis">{items.map((b, i) => (
      <li key={i}><p>{b.text}</p>
        {b.evidence.length ? b.evidence.map((e, n) => <p key={n} className="muted">{e.fact_id && <><FactId>{e.fact_id}</FactId> </>}<q>{e.quote}</q>, from {e.source}</p>)
          : <p className="muted">Passed the fact-check, with no quote to show.</p>}</li>
    ))}</ul>
  </details>
);

// Openings for students and interns, as the server recognises them.
export const StudentBadge = ({ job }) =>
  job.student ? <Badge tone="light">{job.student === "siwes" ? "Mentions SIWES" : "Internship"}</Badge> : null;

const STAGE_TONE = {
  found: "outline", matched: "outline", started: "light", email_drafted: "light", email_approved: "mid",
  email_sent: "dark", applied: "dark", replied: "dark", interview: "dark", offer: "dark",
  failed: "dashed", skipped: "dashed", rejected: "muted", no_response: "muted", withdrawn: "muted",
};
export const StageBadge = ({ row }) => <Badge tone={STAGE_TONE[row.stage]}>{row.stage_label}</Badge>;

export const Downloads = ({ kind, id }) => {
  const { hasCv, askForCv } = useScout();
  const empty = kind === "profile" && !hasCv;
  const base = { cv: `/tailored-cvs/${id}`, letter: `/cover-letters/${id}`, profile: `/profiles/${id}/cv` }[kind];
  return (
    <span className="downloads">
      {[["pdf", "PDF"], ["docx", "Word"], ["tex", "LaTeX code (.tex)"]].map(([ext, name]) => (
        <a key={ext} className="button small" href={`${base}/${ext}`} download onClick={empty ? (e) => { e.preventDefault(); askForCv(); } : undefined} title={ext === "tex" ? "The code behind the document, to edit in Overleaf. To send or print it, download the PDF or Word file." : undefined}
          aria-label={`Download ${kind === "letter" ? "cover letter" : "CV"} as ${name}`}>{name}</a>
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

// Shown when something they tried needs a CV and there isn't one. Closing it leaves them where they were.
export function CvDialog({ onClose, onType, children }) {
  const ref = useRef(null);
  useEffect(() => { ref.current.showModal(); }, []);
  return (
    <dialog ref={ref} aria-labelledby="cv-title" onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 id="cv-title">Scout needs your CV for this</h2>
      <p>It scores jobs, tailors CVs and writes emails from your real experience. Everything else works without one.</p>
      {children}
      <div className="row end gap-top">
        <button type="button" onClick={onType}>Type my details instead</button>
        <button type="button" onClick={onClose}>Not now</button>
      </div>
    </dialog>
  );
}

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
