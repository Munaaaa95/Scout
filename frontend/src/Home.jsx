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
      p.x += (p.tx - p.x) * 0.16; p.y += (p.ty - p.y) * 0.16;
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
    }, 2100);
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

/** The screen stays put while the page scrolls past it, and one scroll, whatever its size, turns one step.
    On phones, scroll snapping (.stop in home.css) makes sure a fast flick from elsewhere stops here instead of flying past. */
function Journey() {
  const [step, setStep] = useState(0);
  const [back, setBack] = useState(false);
  const track = useRef(null);
  const pin = useRef(null);
  const now = useRef(0);
  const pinned = () => getComputedStyle(pin.current).position === "sticky"; // not on very short screens, where it wouldn't fit
  const show = (i) => {
    if (i === now.current) return;
    setBack(i < now.current); now.current = i; setStep(i);
  };
  const place = () => { // how far into the track the page is, and how much scrolling one step takes
    const box = track.current.getBoundingClientRect();
    const room = box.height - window.innerHeight;
    return { into: -box.top, room, gap: room / (STEPS.length - 1) };
  };
  const goTo = (i) => { // instant, and invisible: only the step on the pinned screen changes
    if (!pinned()) return show(i);
    const { into, gap } = place();
    window.scrollTo({ top: Math.round(window.scrollY - into + i * gap), behavior: "instant" });
    show(i);
  };
  useEffect(() => {
    const last = STEPS.length - 1;
    let inside = false, turned = 0, heard = 0, size = 0;
    const onScroll = () => {
      if (!pinned()) return;
      const { into, room, gap } = place();
      const here = into >= -1 && into <= room + 1;
      if (here && !inside) turned = performance.now(); // the scroll that arrives here doesn't also turn a step
      inside = here;
      show(Math.min(Math.max(Math.round(into / gap), 0), last));
    };
    const onWheel = (e) => {
      if (e.ctrlKey || Math.abs(e.deltaY) <= Math.abs(e.deltaX) || !pinned()) return;
      const by = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? window.innerHeight : 1);
      const down = by > 0, { into, room } = place();
      const time = performance.now(), quiet = time - heard, was = size;
      heard = time; size = Math.abs(by);
      if (into < -1 || into > room + 1) { // about to scroll onto it: stop at the first step, or the last when coming back up
        const left = down ? -into : into - room;
        if (left > 0 && left <= size) { e.preventDefault(); goTo(down ? 0 : last); inside = true; turned = time; }
        return;
      }
      // A trackpad keeps sending smaller and smaller scrolls after the fingers lift. Those belong to the step already turned.
      const fresh = time - turned > 320 && (quiet > 90 || size > was || (size === was && size >= 80));
      if (!fresh) return e.preventDefault();
      if (now.current === (down ? last : 0)) return; // done here, so the page moves on
      e.preventDefault();
      turned = time;
      goTo(now.current + (down ? 1 : -1));
    };
    let finger = null; // where a touch began: {x, y, turned}
    const onTouch = (e) => { finger = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null; };
    const onDrag = (e) => {
      if (!finger || e.touches.length !== 1 || !pinned()) return;
      const by = finger.y - e.touches[0].clientY, { into, room } = place();
      if (finger.native === undefined) {
        if (!by || Math.abs(by) < Math.abs(finger.x - e.touches[0].clientX)) return;
        const outside = into < -2 || into > room + 2;
        const leaving = by > 0 ? into >= room - 2 : into <= 2;
        finger.native = outside || leaving;
        document.documentElement.style.scrollSnapType = leaving ? "none" : ""; // or a gentle flick would be pulled back in
      }
      if (finger.native) return;
      if (e.cancelable) e.preventDefault();
      if (finger.turned || Math.abs(by) < 30) return;
      finger.turned = true;
      const next = now.current + (by > 0 ? 1 : -1);
      if (STEPS[next]) goTo(next);
    };
    const onKey = (e) => {
      const way = ["ArrowDown", "PageDown"].includes(e.key) ? 1 : ["ArrowUp", "PageUp"].includes(e.key) ? -1 : 0;
      const { into, room } = place();
      if (!way || e.altKey || e.ctrlKey || e.metaKey || into < -1 || into > room + 1 || !pinned() || !STEPS[now.current + way]) return;
      e.preventDefault();
      goTo(now.current + way);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    window.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("keydown", onKey);
    window.addEventListener("touchstart", onTouch, { passive: true });
    window.addEventListener("touchmove", onDrag, { passive: false });
    return () => {
      window.removeEventListener("scroll", onScroll); window.removeEventListener("resize", onScroll);
      window.removeEventListener("wheel", onWheel); window.removeEventListener("keydown", onKey);
      window.removeEventListener("touchstart", onTouch); window.removeEventListener("touchmove", onDrag);
      document.documentElement.style.scrollSnapType = "";
    };
  }, []);
  const Stage = STEPS[step][2];
  return (
    <section className="track" id="how" ref={track} style={{ "--steps": STEPS.length }}>
      {STEPS.map(([name], i) => <i key={name} className="stop" style={{ "--i": i }} aria-hidden="true" />)}
      <div className="pin" ref={pin}>
        <h2>Follow one application</h2>
        <div className="journey">
          <ol>
            {STEPS.map(([name, text], i) => (
              <li key={name} className={i === step ? "on" : i < step ? "past" : ""}>
                <button type="button" aria-current={i === step ? "step" : undefined} onClick={() => goTo(i)}>{name}</button>
                {i === step && <p>{text}</p>}
              </li>
            ))}
          </ol>
          <div className="stage"><div key={step} className={"stage-in" + (back ? " back-in" : "")}><Stage /></div></div>
        </div>
      </div>
    </section>
  );
}

// ---------- pitch yourself ----------

const PITCH = [
  ["Just your CV", "Roles, dates and skills. True, but anyone in your job could have written it."],
  ["Add your story", "“I ran a snack stall at university and logged every sale in a spreadsheet.”"],
  ["Add what came of it", "“The numbers told me to drop half the menu. We sold out most Fridays.”"],
  ["Add your voice", "Paste an email you've written and like. Scout matches how you sound."],
];

/** The same email, growing as Ada adds to her pitch. It plays once when it comes into view, then it's the visitor's. */
function Pitch() {
  const [level, setLevel] = useState(() => (calm() ? 3 : 0));
  const [playing, setPlaying] = useState(false);
  const touched = useRef(calm());
  const box = useRef(null);
  useEffect(() => {
    const watch = new IntersectionObserver(([e]) => { if (e.isIntersecting && !touched.current) { touched.current = true; setPlaying(true); } }, { threshold: 0.6 });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (!playing) return;
    if (level === 3) return setPlaying(false);
    const timer = setTimeout(() => setLevel(level + 1), 1100);
    return () => clearTimeout(timer);
  }, [playing, level]);
  return (
    <section className="band pitch" id="pitch">
      <div>
        <h2>Pitch yourself, and the email stops sounding like everyone else's</h2>
        <ol className="pitch-steps">
          {PITCH.map(([name, text], i) => (
            <li key={name} className={i <= level ? "in" : ""}>
              <button type="button" aria-pressed={i === level} onClick={() => { touched.current = true; setPlaying(false); setLevel(i); }}>{name}</button>
              <p>{text}</p>
            </li>
          ))}
        </ol>
      </div>
      <div className="letter" ref={box}>
        <p className="sheet-top"><span>From Ada Obi</span><span>To Kudi Ledger</span></p>
        <p>Hello Kudi Ledger team,</p>
        <p key={level === 3 ? "voice" : "plain"} className={level === 3 ? "fresh" : ""}>{level === 3
          ? "I'm Ada Obi. I write the weekly sales reports at Lumen Foods, all in SQL, and our finance team works from them."
          : "I'm Ada Obi, a Data Analyst at Lumen Foods. I write weekly sales reports in SQL for the finance team."}</p>
        {level > 0 && <p><span className="fresh">{level === 3 ? "Back at university I ran a snack stall, and I logged every single sale in a spreadsheet." : "At university, I ran a snack stall and logged every sale in a spreadsheet."}</span>
          {level > 1 && <> <span className="fresh">{level === 3 ? "The numbers said drop half the menu, so I did. We sold out most Fridays." : "The numbers told me to drop half the menu, and we sold out most Fridays."}</span></>}</p>}
        {level === 0 && <p className="blank">What makes you different goes here.</p>}
      </div>
      <p className="pitch-foot">You can also add your resume, your LinkedIn text and posts, and your GitHub. All of it is optional. Scout can state your pitch as fact, so keep it true.</p>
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
  ["Your best projects", "Add your GitHub or website, and Scout can put the right projects forward for each job."],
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

// ---------- the closing glass ----------

/** How a round piece of glass bends what's behind it: nothing in the middle, more and more towards the rim. Red is sideways, green up and down. */
function bendMap(size) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d"), img = g.createImageData(size, size);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const nx = (x / (size - 1)) * 2 - 1, ny = (y / (size - 1)) * 2 - 1, r = Math.hypot(nx, ny);
    const t = Math.min(Math.max((r - 0.5) / 0.5, 0), 1), pull = r ? (t * t * (r > 1 ? 1 : r)) / r : 0;
    img.data.set([127.5 - nx * pull * 127, 127.5 - ny * pull * 127, 128, 255], (y * size + x) * 4);
  }
  g.putImageData(img, 0, 0);
  return c.toDataURL();
}

/** Glass over the same wall of jobs. Only Chrome and Edge can bend a live background; other browsers get the same glass, frosted. */
function Glass({ children }) {
  const box = useRef(null);
  const glass = useRef(null);
  const [bend, setBend] = useState(null); // {size, map}
  useEffect(() => {
    if (!("chrome" in window) || !CSS.supports("backdrop-filter", "url(#a)")) return;
    const map = bendMap(200);
    const watch = new ResizeObserver(([e]) => setBend({ size: Math.round(e.contentRect.width), map }));
    watch.observe(glass.current);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (calm()) return;
    const onScroll = () => { // the jobs slide behind the glass as the page moves, never by themselves
      const top = box.current.getBoundingClientRect().top;
      if (top < window.innerHeight) box.current.style.setProperty("--slide", `${Math.round(top * 0.35)}px`);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  const light = (e) => {
    const r = glass.current.getBoundingClientRect();
    glass.current.style.setProperty("--light", `${Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2) + Math.PI / 2}rad`);
  };
  return (
    <section className="closing" ref={box} onPointerMove={light}>
      <div className="closing-wall" aria-hidden="true">
        {WALL.slice(0, 8).map((row, r) => <div key={r}>{[...row, ...WALL[(r + 4) % 9]].map((job, i) => <span key={i}>{Array.isArray(job) ? job[0] : job}</span>)}</div>)}
      </div>
      {bend && (
        <svg width="0" height="0" className="sr" aria-hidden="true">
          <filter id="bend" x="0" y="0" width={bend.size} height={bend.size} filterUnits="userSpaceOnUse" colorInterpolationFilters="sRGB">
            <feImage href={bend.map} x="0" y="0" width={bend.size} height={bend.size} preserveAspectRatio="none" result="map" />
            <feGaussianBlur in="map" stdDeviation="3" result="smooth" />
            <feDisplacementMap in="SourceGraphic" in2="smooth" scale={bend.size * 0.27} xChannelSelector="R" yChannelSelector="G" />
            <feGaussianBlur stdDeviation="0.7" />
          </filter>
        </svg>
      )}
      <div className="glass" ref={glass}>
        <div className="glass-bend" style={bend ? { backdropFilter: "url(#bend) brightness(1.5)" } : undefined} />
        <div className="glass-core" />
        <div className="glass-rim" />
        <div className="glass-text">{children}</div>
      </div>
    </section>
  );
}

const Blend = ({ to }) => <div className={`blend ${to}`} aria-hidden="true" />;

export default function Home({ me }) {
  const open = me.signups !== "closed" || me.first;
  const join = me.user ? <a className="button invert" href="#/overview">Open Scout</a>
    : open ? <a className="button invert" href="#/sign-up">Create your account</a> : <a className="button invert" href="#/sign-in">Sign in</a>;
  const note = me.user ? null : me.signups === "invite" && !me.first ? "You need an invitation to join. Been invited? Sign up with that same email address."
    : open ? "You can look around before you add a CV." : "Scout isn't taking new accounts right now.";
  const jump = (id) => document.getElementById(id).scrollIntoView({ behavior: calm() ? "auto" : "smooth" });
  return (
    <div className="home">
      <header className="top">
        <a className="home-brand" href="#/home">Scout</a>
        <div className="top-links">
          <button type="button" className="ghost wide-only" onClick={() => jump("how")}>How it works</button>
          <button type="button" className="ghost wide-only" onClick={() => jump("pitch")}>Pitch yourself</button>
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
        <Blend to="to-light" />
        <Journey />
        <Pitch />
        <Blend to="to-dark" />
        <Truth />
        <Blend to="to-light" />
        <section className="band">
          <h2>What else it can do</h2>
          <dl className="abilities">{ABILITIES.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}</dl>
        </section>
        <Control />
        <Blend to="to-dark" />
        <Glass>
          <h2>Somewhere in there is a job that fits you.</h2>
          {me.user ? <a className="button invert" href="#/overview">Open Scout</a> : <><a className="button invert" href={open ? "#/sign-up" : "#/sign-in"}>{open ? "Create your account" : "Sign in"}</a>
            {open && <p>Already have one? <a href="#/sign-in">Sign in</a></p>}</>}
        </Glass>
      </main>
      <footer className="foot"><span>Scout</span><span>The people, companies and scores on this page are made-up examples.</span></footer>
    </div>
  );
}
