import { useEffect, useRef, useState } from "react";
import "./home.css";

/* The homepage for people who aren't signed in (and at #/home for anyone). Every name, company and score on it is made up. */

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- the wall of jobs, and the lens that finds the ones that fit ----------

// A job that fits has a score, why, and what's missing.
const WALL = [
  ["Site Engineer", "Forklift Operator", "Night Auditor", "Dental Nurse", "Pastry Chef", "Tax Manager"],
  ["Truck Driver", ["Data Analyst", 88, "SQL and Excel, both on your CV", "no Power BI"], "Estate Surveyor", "Sous Chef", ["BI Intern", 74, "your SQL reports", "asks for a final-year student"], "Lab Scientist"],
  ["Warehouse Lead", "Hotel Manager", "Payroll Officer", "Welder", "Radio Presenter", "Tailor"],
  ["Pharmacist", "Zonal Sales Head", ["Reporting Analyst", 91, "weekly reports for a finance team", "would like some Power BI"], "Fleet Manager", "Florist", "Architect"],
  ["Chief Accountant", "Lifeguard", "Android Developer", "Legal Counsel", "Barista", "Nurse"],
  ["Plumber", ["Operations Analyst", 79, "Excel tracking across two teams", "one year less experience"], "Event Planner", "Actuary", "HVAC Technician", "Editor"],
  ["Store Keeper", "Security Supervisor", "Civil Engineer", "Mechanic", "Optician", "Pilot"],
  ["Receptionist", "Farm Manager", ["Junior Data Engineer", 67, "Python and SQL", "no cloud experience"], "Cashier", "Surveyor", "Chef"],
  ["Procurement Lead", "Photographer", "Geologist", "Crane Operator", "Translator", "Baker"],
];
const FITS = WALL.flat().filter(Array.isArray);

function Jobs({ refs }) {
  return WALL.map((row, r) => (
    <div key={r} className="wall-row">
      {row.map((job) => Array.isArray(job)
        ? <b key={job[0]} ref={refs && ((el) => { refs.current[FITS.indexOf(job)] = el; })}>{job[0]}</b>
        : <span key={job}>{job}</span>)}
    </div>
  ));
}

function Lens() {
  const wall = useRef(null);
  const fits = useRef([]);
  const at = useRef({ x: 0, y: 0, tx: 0, ty: 0, frame: 0, held: false });
  const [found, setFound] = useState(2);
  const [playing, setPlaying] = useState(() => !calm());

  const centre = (i) => { const el = fits.current[i]; return { x: el.offsetLeft + el.offsetWidth / 2, y: el.offsetTop + el.offsetHeight / 2 }; };
  const place = () => {
    wall.current?.style.setProperty("--x", `${at.current.x}px`);
    wall.current?.style.setProperty("--y", `${at.current.y}px`);
  };
  const moveTo = (x, y, now) => {
    const p = at.current;
    p.tx = x; p.ty = y;
    if (now) { p.x = x; p.y = y; return place(); }
    if (p.frame) return;
    const step = () => {
      p.x += (p.tx - p.x) * 0.09; p.y += (p.ty - p.y) * 0.09;
      place();
      p.frame = Math.hypot(p.tx - p.x, p.ty - p.y) > 0.4 ? requestAnimationFrame(step) : 0;
    };
    p.frame = requestAnimationFrame(step);
  };
  const visible = () => FITS.map((_, i) => i).filter((i) => { const c = centre(i); return c.x > 70 && c.x < wall.current.clientWidth - 70; });

  useEffect(() => {
    const settle = () => {
      const can = visible();
      const i = can.includes(2) ? 2 : can[0] ?? 2;
      const c = centre(i);
      setFound(i); moveTo(c.x, c.y, true);
    };
    settle();
    const watch = new ResizeObserver(settle);
    watch.observe(wall.current);
    return () => { watch.disconnect(); cancelAnimationFrame(at.current.frame); at.current.frame = 0; };
  }, []);

  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => {
      if (at.current.held || document.hidden) return;
      setFound((was) => {
        const can = visible();
        return can.length ? can[(can.indexOf(was) + 1) % can.length] : was;
      });
    }, 3400);
    return () => clearInterval(timer);
  }, [playing]);
  useEffect(() => { if (!at.current.held) { const c = centre(found); moveTo(c.x, c.y, calm()); } }, [found]);

  const follow = (e) => {
    const box = wall.current.getBoundingClientRect();
    const x = e.clientX - box.left, y = e.clientY - box.top;
    at.current.held = true;
    moveTo(x, y, calm());
    const near = FITS.map((_, i) => { const c = centre(i); return [Math.hypot(c.x - x, c.y - y), i]; }).sort((a, b) => a[0] - b[0])[0];
    if (near[0] < 130) setFound(near[1]);
  };
  const [title, score, why, gap] = FITS[found];
  return (
    <div className="lens-side">
      <div className="wall" ref={wall} aria-hidden="true" onPointerMove={follow} onPointerDown={follow} onPointerLeave={() => { at.current.held = false; }}>
        <div className="wall-dim"><Jobs refs={fits} /></div>
        <div className="wall-lit"><Jobs /></div>
        <div className="lens" />
      </div>
      <div className="found">
        <span className="found-score">{score}</span>
        <p><strong>{title}</strong><br />Fits: {why}. Gap: {gap}.</p>
        <button type="button" className="ghost" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause the moving lens" : "Move the lens"}>{playing ? "Pause" : "Play"}</button>
      </div>
    </div>
  );
}

// ---------- one job, start to finish ----------

function Approve() {
  const [sent, setSent] = useState(false);
  return (
    <div className="sheet">
      <p className="sheet-top"><span>To: careers@kudiledger.example</span><b className="tag">{sent ? "Approved" : "Draft"}</b></p>
      <h4>Application: Reporting Analyst - Ada Obi</h4>
      <p>Hello Kudi Ledger team,</p>
      <p>I'm Ada Obi, a data analyst who writes weekly SQL sales reports for a finance team…</p>
      <div className="sheet-foot">
        <button type="button" className="primary" onClick={() => setSent(!sent)}>{sent ? "Undo" : "Approve this email"}</button>
        <span role="status">{sent ? "Now it can go out, from Ada's own Gmail." : "Nothing leaves until you press this. Try it."}</span>
      </div>
    </div>
  );
}

const STEPS = [
  ["Reads your CV", "Upload a PDF or Word file. Scout turns it into facts, each with its own label, and you check them first.", () => (
    <div className="sheet">
      <h4>Ada Obi</h4><p>Data Analyst, Lumen Foods</p>
      <ul className="facts-list">
        <li><code>exp1-a1</code> Wrote weekly sales reports in SQL for the finance team</li>
        <li><code>exp1-a2</code> Tracked stock in Excel for two warehouses</li>
        <li><code>exp1-a3</code> Trained 4 new staff on the reporting sheet</li>
      </ul>
      <p className="soft">Later, every bullet on a CV Scout tailors points back to one of these.</p>
    </div>)],
  ["Searches the market", "Nigerian job boards, company career pages, remote listings and the wider web, in one search.", () => (
    <div className="sources">
      {["MyJobMag", "HotNigerianJobs", "Company career pages", "Himalayas, for remote work", "Google Search"].map((s, i) => <div key={s} style={{ "--i": i }}><span>{s}</span><i /></div>)}
      <p>One list, with a link back to every original posting.</p>
    </div>)],
  ["Scores every match", "Each score comes with reasons and gaps, so you can tell quickly whether a job is worth your time.", () => (
    <div className="sheet">
      <div className="big-score"><b>91</b><div><h4>Reporting Analyst</h4><p>Kudi Ledger, Lagos</p></div></div>
      <div className="meter"><i /></div>
      <dl className="why"><dt>Fits</dt><dd>Writes weekly reports for a finance team. Strong SQL.</dd><dt>Gap</dt><dd>Would like some Power BI.</dd></dl>
    </div>)],
  ["Tailors your CV", "It reorders and rewords what you've done for this job. Your titles, dates and employers are copied, never written by AI.", () => (
    <div className="before-after">
      <div><h4>Your CV</h4><p>Wrote weekly sales reports in SQL for the finance team</p></div>
      <div><h4>For this job</h4><p>Produced weekly SQL sales reports for the finance team</p></div>
      <p className="soft">Download it as a PDF, a Word document or LaTeX code.</p>
    </div>)],
  ["Writes the email", "Scout reads the company's website, finds what connects it to your work, and drafts an email about that.", () => (
    <div className="link-up">
      <div><h4>What they do</h4><p>Bookkeeping for small shops</p></div>
      <i aria-hidden="true" />
      <div><h4>What you've done</h4><p>Weekly sales reports for a finance team</p></div>
      <blockquote>“What caught my attention is that you keep the books for small shops. At Lumen Foods, I write the weekly sales reports our finance team uses.”</blockquote>
    </div>)],
  ["Waits for you", "You read it, change what you like and approve it. Then Scout tracks replies you record and reminds you to follow up.", Approve],
];

function Journey() {
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(() => !calm());
  const [inView, setInView] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    const watch = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { threshold: 0.35 });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const moving = playing && inView;
  useEffect(() => {
    if (!moving) return;
    const timer = setTimeout(() => (step === STEPS.length - 1 ? setPlaying(false) : setStep(step + 1)), 6000);
    return () => clearTimeout(timer);
  }, [moving, step]);
  const Stage = STEPS[step][2];
  return (
    <section className="band" id="how" ref={box}>
      <div className="band-head">
        <h2>Follow one application</h2>
        <button type="button" onClick={() => { if (!playing && step === STEPS.length - 1) setStep(0); setPlaying(!playing); }}>{playing ? "Pause" : step === STEPS.length - 1 ? "Play again" : "Play"}</button>
      </div>
      <div className="journey">
        <ol className={moving ? "moving" : ""}>
          {STEPS.map(([name, text], i) => (
            <li key={name} className={i === step ? "on" : ""}>
              <button type="button" aria-current={i === step ? "step" : undefined} onClick={() => { setPlaying(false); setStep(i); }}>{name}</button>
              {i === step && <p>{text}</p>}
            </li>
          ))}
        </ol>
        <div className="stage" onPointerDown={() => setPlaying(false)} onFocus={() => setPlaying(false)}><div key={step} className="stage-in"><Stage /></div></div>
      </div>
    </section>
  );
}

// ---------- the fact-check ----------

const LIES = [
  ["Add a skill I don't have", "Wrote weekly sales reports in SQL ", "and Power BI", " for the finance team", "Your CV never mentions Power BI."],
  ["Make up a result", "Wrote weekly sales reports in SQL for the finance team", ", cutting errors by 40%", "", "The number 40 isn't in the line it came from."],
  ["Promote me", "", "Led the team that wrote", " weekly sales reports in SQL for the finance team", "You wrote them. Your CV doesn't say you led anyone."],
];

function Truth() {
  const [lie, setLie] = useState(0);
  const [, before, added, after, why] = LIES[lie];
  return (
    <section className="band dark" id="truth">
      <div className="truth">
        <div>
          <h2>Try to make it lie</h2>
          <p>AI likes to exaggerate. Scout compares what it writes with your real CV and takes out what it can't find there.</p>
          <div className="temptations">
            {LIES.map(([label], i) => <button key={label} type="button" aria-pressed={i === lie} onClick={() => setLie(i)}>{label}</button>)}
          </div>
        </div>
        <div className="verdict" aria-live="polite">
          <div key={lie} className="stage-in">
            <h3>AI wrote</h3>
            <p className="claim">{before}<del>{added}</del>{after}</p>
            <p className="stopped"><b>Stopped.</b> {why}</p>
            <h3>What goes on your CV</h3>
            <p className="claim kept">Wrote weekly sales reports in SQL for the finance team</p>
          </div>
        </div>
      </div>
      <p className="soft">No check catches everything. That's why you read each document before it goes anywhere.</p>
    </section>
  );
}

// ---------- everything else ----------

const ABILITIES = [
  ["Jobs, internships and SIWES", "Students get their own search, and emails that state their level, dates and school documents."],
  ["Companies with no opening", "Give Scout an address and it asks whether there's a place for you, without pretending there's a vacancy."],
  ["A whole list at once", "Upload a spreadsheet of up to 100 companies. Scout researches each one and drafts its email."],
  ["Jobs you found yourself", "Paste a link or the text of a posting from anywhere, and Scout treats it like the rest."],
  ["Cover letters", "One page, for the exact role and company, built on examples from your CV."],
  ["Your side of the story", "Pitch yourself in your own words. Scout uses what your CV leaves out."],
  ["Replies and follow-ups", "Paste a reply to get a suggested answer. After a week of silence, Scout can draft a polite nudge."],
  ["Every application, tracked", "See what's matched, drafted, sent, answered or finished in one place."],
];
const MODES = [
  ["Only drafts", "Scout writes. You copy the email and send it yourself."],
  ["One by one", "You approve each email, then send it from your Gmail. Scout starts here."],
  ["In batches", "You approve several together. They go out one at a time, in working hours."],
  ["Automatic", "The first email to any company still waits for you. Later ones go only if they pass every check."],
];

function Control() {
  const [mode, setMode] = useState(1);
  return (
    <section className="band control">
      <div>
        <h2>You decide how much it does</h2>
        <div className="modes" role="group" aria-label="How emails go out" style={{ "--at": mode }}>
          {MODES.map(([name], i) => <button key={name} type="button" aria-pressed={i === mode} onClick={() => setMode(i)}>{name}</button>)}
        </div>
        <p className="mode-text" aria-live="polite">{MODES[mode][1]}</p>
      </div>
      <ul className="promises">
        <li><strong>One switch stops everything.</strong> Pause, and nothing more is sent.</li>
        <li><strong>Scout can't read your inbox.</strong> Your Gmail sign-in is stored encrypted.</li>
        <li><strong>Google's Gemini does the reading and writing,</strong> so your CV is sent to it for that.</li>
        <li><strong>Your data stays yours.</strong> Download it or delete it from Settings.</li>
      </ul>
    </section>
  );
}

export default function Home({ me }) {
  const open = me.signups !== "closed" || me.first;
  const join = me.user ? <a className="button invert" href="#/overview">Open Scout</a>
    : open ? <a className="button invert" href="#/sign-up">Create your account</a> : <a className="button invert" href="#/sign-in">Sign in</a>;
  const note = me.user ? null : me.signups === "invite" && !me.first ? "Scout is invite-only for now. Use the email its owner added for you."
    : open ? "You can look around before you add a CV." : "Scout isn't taking new accounts right now.";
  const jump = (id) => document.getElementById(id).scrollIntoView({ behavior: calm() ? "auto" : "smooth" });
  return (
    <div className="home">
      <header className="top">
        <a className="home-brand" href="#/home">Scout</a>
        <div className="top-links">
          <button type="button" className="ghost wide-only" onClick={() => jump("how")}>How it works</button>
          <button type="button" className="ghost wide-only" onClick={() => jump("truth")}>How it stays honest</button>
          {!me.user && <a className="ghost" href="#/sign-in">Sign in</a>}
          {me.user ? <a className="button" href="#/overview">Open Scout</a> : open && <a className="button" href="#/sign-up">Create account</a>}
        </div>
      </header>
      <main className="home-main">
        <section className="opening">
          <div className="opening-text">
            <h1>Scout finds the jobs that fit you, then writes the application.</h1>
            <p>It searches the market, scores each job against your CV, and drafts a tailored CV and email. You approve what goes out.</p>
            <div className="join">{join}{!me.user && open && <a className="ghost" href="#/sign-in">I have an account</a>}</div>
            {note && <p className="soft">{note}</p>}
          </div>
          <Lens />
        </section>
        <Journey />
        <Truth />
        <section className="band">
          <h2>What else it can do</h2>
          <dl className="abilities">{ABILITIES.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}</dl>
        </section>
        <Control />
        <section className="closing">
          <div className="closing-lens"><h2>Somewhere in there is a job that fits you.</h2>
            {me.user ? <a className="button primary" href="#/overview">Open Scout</a> : <><a className="button primary" href={open ? "#/sign-up" : "#/sign-in"}>{open ? "Create your account" : "Sign in"}</a>
              {open && <p>Already have one? <a href="#/sign-in">Sign in</a></p>}</>}
          </div>
        </section>
      </main>
      <footer className="foot"><span>Scout</span><span>The people, companies and scores on this page are made-up examples.</span></footer>
    </div>
  );
}
