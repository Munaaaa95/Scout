import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, plural, signedOut } from "./api.js";
import { ScoutContext } from "./context.js";
import { ConfirmDialog, Loading, Note, TaskButton } from "./ui.jsx";
import Overview from "./pages/Overview.jsx";
import Jobs from "./pages/Jobs.jsx";
import Applications from "./pages/Applications.jsx";
import Emails from "./pages/Emails.jsx";
import Companies from "./pages/Companies.jsx";
import Profile from "./pages/Profile.jsx";
import Settings from "./pages/Settings.jsx";
import DocumentPage from "./pages/DocumentPage.jsx";
import Review from "./pages/Review.jsx";
import Write from "./pages/Write.jsx";
import People from "./pages/People.jsx";
import Pitch from "./pages/Pitch.jsx";
import NeedsCv from "./pages/NeedsCv.jsx";

const PAGES = {
  overview: ["Overview", Overview], profile: ["Your CV and details", Profile], jobs: ["Find jobs", Jobs],
  applications: ["Applications", Applications], emails: ["Emails", Emails], pitch: ["Pitch yourself", Pitch], write: ["Email a company", Write], companies: ["Company lists", Companies],
  settings: ["Settings", Settings], people: ["People and limits", People],
};
const ICONS = {
  overview: "M3 11 12 4l9 7M6 9.5V20h12V9.5", profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21c1-4 4-6 8-6s7 2 8 6",
  jobs: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM16 16l5 5", applications: "M5 4h14v16H5zM9 9h6M9 13h6M9 17h3",
  emails: "M3 6h18v12H3zM3 7l9 7 9-7", pitch: "M4 5h16v11H11l-4 4v-4H4ZM8 9h8M8 12h5", write: "M4 20l1-4L16 5l3 3L8 19l-4 1ZM14 7l3 3", companies: "M5 21V4h9v17M14 10h5v11M3 21h18M8 8h3M8 12h3M8 16h3",
  people: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM2.5 20c.6-4 3-6 6.5-6s5.900 2 6.500 6M16 4.500a3.500 3.500 0 0 1 0 6.500M18 14.500c2 .8 3.200 2.600 3.500 5.500",
  settings: "M4 7h10M18 7h2M4 17h2M10 17h10M16 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM8 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z",
};
const TIER = { 1: "You send every email yourself", 2: "You approve every email", 3: "You approve, one by one or in batches" };
// Pages that are only about your own applications, and what each will do once you've added a CV. Everything else opens without one.
const NEEDS_CV = {
  applications: "Every job and company you're working on will be listed here, with how far each one has got.",
  emails: "Scout drafts emails to employers from your CV. They'll wait here for you to read and approve.",
  pitch: "Tell Scout what your CV leaves out, and it uses that in your emails and letters.",
  write: "Give Scout an employer's address and it drafts the email from your CV.",
  companies: "Upload a list of companies and Scout drafts an email to each one from your CV.",
};
const readRoute = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
export const go = (path) => { window.location.hash = "/" + path; };

export default function App({ user }) {
  const [route, setRoute] = useState(readRoute);
  const [status, setStatus] = useState(null);
  const [profiles, setProfiles] = useState(null);
  const [profileId, setProfileId] = useState(null);
  const [profile, setProfile] = useState(null);
  const [tracker, setTracker] = useState(null);
  const [discovery, setDiscovery] = useState(null);
  const [busy, setBusy] = useState({});
  const [results, setResults] = useState({}); // what the last job refresh and matching run found
  const [toast, setToast] = useState(null);
  const [confirmation, setConfirmation] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const running = useRef(new Set());
  const current = useRef(null); // the profile on screen, so late answers for another one are ignored

  useEffect(() => {
    const onHash = () => { setRoute(readRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!toast || toast.error) return;
    const timer = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(timer);
  }, [toast]);

  const loadStatus = useCallback(async () => setStatus(await api("/status")), []);

  const refresh = useCallback(async () => {
    const id = current.current;
    await Promise.all([
      loadStatus(),
      id && api(`/profiles/${id}`).then((p) => { if (current.current === id) setProfile(p); }),
      id && api(`/profiles/${id}/tracker`).then((t) => { if (current.current === id) setTracker(t); }),
      id && api(`/profiles/${id}/discovery`).then((d) => { if (current.current === id) setDiscovery(d); }),
    ]);
  }, [loadStatus]);

  const selectProfile = useCallback((id) => {
    current.current = id;
    localStorage.setItem("scout.profile", id);
    setProfile(null); setTracker(null); setDiscovery(null); setResults({}); setProfileId(id);
    return refresh();
  }, [refresh]);

  const loadProfiles = useCallback(async (selectId) => {
    const list = await api("/profiles");
    setProfiles(list);
    if (!list.length) { current.current = null; setProfileId(null); setProfile(null); setTracker(null); setDiscovery(null); }
    const wanted = selectId || localStorage.getItem("scout.profile");
    const pick = list.find((p) => p.id === wanted) || list[0];
    if (pick) await selectProfile(pick.id);
  }, [selectProfile]);

  const start = useCallback(async () => {
    setLoadError(null);
    try { await Promise.all([loadStatus(), loadProfiles()]); }
    catch (e) { setLoadError(e.message); }
  }, [loadStatus, loadProfiles]);
  useEffect(() => { start(); }, [start]);

  // Company lists are worked through in the background, so keep the numbers moving while one runs.
  const listsRunning = Boolean(status?.company_lists_running.length);
  useEffect(() => {
    if (!listsRunning) return;
    const timer = setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 8000);
    return () => clearInterval(timer);
  }, [listsRunning, refresh]);

  // While Scout searches the job market, follow its progress; when it ends, load what it found.
  const searching = discovery?.status === "running";
  useEffect(() => {
    if (!searching) return;
    const id = current.current;
    let fit = 0;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const d = await api(`/profiles/${id}/discovery`);
        if (current.current !== id) return;
        if (d.status === "running") {
          if (d.result.matches === fit) return setDiscovery(d);
          fit = d.result.matches; // more jobs have been scored, so show them already
          return await refresh();
        }
        await refresh();
        setToast(d.status === "done" ? { text: `Search finished. ${plural(d.result.matches, "job")} fit you.` } : { text: d.step, error: true });
      } catch { /* Scout may be restarting; try again next time */ }
    }, 2000);
    return () => clearInterval(timer);
  }, [searching, refresh]);

  // Run one named task at a time; report success or the error. Returns undefined if it failed.
  const run = useCallback(async (task, fn, done) => {
    if (running.current.has(task)) return undefined;
    running.current.add(task);
    setBusy((b) => ({ ...b, [task]: true }));
    try {
      const result = await fn();
      if (done) setToast({ text: typeof done === "function" ? done(result) : done });
      return result;
    } catch (e) {
      setToast({ text: e.message, error: true });
      return undefined;
    } finally {
      running.current.delete(task);
      setBusy((b) => ({ ...b, [task]: false }));
    }
  }, []);

  // For reading data: unlike run, never skipped because an earlier read is still going.
  const read = useCallback(async (path) => {
    try { return await api(path); }
    catch (e) { setToast({ text: e.message, error: true }); return undefined; }
  }, []);

  const confirm = useCallback((title, text, action) =>
    new Promise((resolve) => setConfirmation({ title, text, action, resolve })), []);

  const actions = useMemo(() => ({
    uploadCv: (file) => run("upload-cv", async () => {
      const created = await api("/profiles", { method: "POST", body: file, type: file.type || "application/octet-stream" });
      await loadProfiles(created.id);
      return created;
    }, "CV read. Check that the details are right."),
    refreshJobs: () => run("refresh-jobs", async () => {
      const r = await api("/jobs/refresh", { method: "POST" });
      setResults((x) => ({ ...x, refresh: r }));
      await refresh();
      return r;
    }, (r) => `${plural(r.new, "new job")} found, ${r.updated} updated.`),
    findMatches: () => run("find-matches", async () => {
      const id = current.current;
      const r = await api(`/profiles/${id}/matches`, { method: "POST", json: {} });
      if (current.current === id) setResults((x) => ({ ...x, match: r }));
      await refresh();
      return r;
    }, (r) => `${plural(r.scored, "job")} scored, ${r.already_scored} already up to date.`),
  }), [run, refresh, loadProfiles]);

  const signOut = () => run("sign-out", async () => { await api("/auth/sign-out", { method: "POST" }); signedOut(); });

  const scout = {
    user, signOut, status, profiles, profileId, profile, tracker, discovery, busy, results, route,
    run, read, refresh, selectProfile, loadProfiles, confirm, notify: (text) => setToast({ text }), ...actions,
  };

  const [name = "overview", arg] = route;
  const isDoc = name === "cv" || name === "letter";
  const active = isDoc ? "applications" : name === "review" ? "emails" : PAGES[name] && (name !== "people" || user.owner) ? name : "overview";
  const Current = PAGES[active][1];
  const ready = status && profiles && (!profiles.length || (profile && tracker));

  let content;
  if (loadError) content = <Note strong><p>{loadError}</p><button type="button" onClick={start}>Try again</button></Note>;
  else if (!ready) content = <Loading />;
  else if (isDoc && arg) content = <DocumentPage key={name + arg} kind={name} id={arg} />;
  else if (name === "review" && arg && profile) content = <Review key={arg} id={arg} />;
  else if (!profile && NEEDS_CV[active]) content = <NeedsCv title={PAGES[active][0]} what={NEEDS_CV[active]} />;
  else content = <Current key={profileId} />;

  return (
    <ScoutContext.Provider value={scout}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main").focus(); }}>Skip to content</a>
      <div className="shell">
        <aside>
          <a className="brand" href="#/overview">Scout</a>
          <nav aria-label="Main">
            {Object.entries(PAGES).filter(([key]) => key !== "people" || user.owner).map(([key, [label]]) => (
              <a key={key} href={`#/${key}`} aria-current={active === key ? "page" : undefined}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[key]} /></svg>
                <span className="grow">{label}</span>
                {key === "emails" && status?.review_queue > 0 && <span className="count" aria-label={`${status.review_queue} to review`}>{status.review_queue}</span>}
              </a>
            ))}
          </nav>
          {status && (
            <div className="side-status">
              <div className="side-user"><span className="grow" title={user.email}>{user.name}</span>
                <TaskButton task="sign-out" className="small" busyLabel="Signing out…" onClick={signOut}>Sign out</TaskButton></div>
              {profiles?.length > 1 && (
                <label>CV in use
                  <select value={profileId || ""} onChange={(e) => run("switch", () => selectProfile(e.target.value))}>
                    {profiles.map((p) => <option key={p.id} value={p.id}>{p.full_name} · {new Date(p.created_at).toLocaleDateString()}</option>)}
                  </select>
                </label>
              )}
              <div>{status.gmail.connected ? "Gmail connected" : <a className="button" href="/gmail/connect" target="_blank" rel="noreferrer">Connect Gmail</a>}</div>
              {status.paused && <div><a href="#/settings"><strong>Sending is paused</strong></a></div>}
              <div>{status.auto_send ? <strong>Auto-send is on</strong> : TIER[status.tier]}</div>
              <div>{status.sends_today} of {status.max_sends_per_day} sent in 24 hours</div>
            </div>
          )}
        </aside>
        <main id="main" tabIndex={-1}>{content}</main>
      </div>
      <div className="toast-area" role="status" aria-live="polite">
        {toast && (
          <div className={"toast" + (toast.error ? " error" : "")}>
            <span>{toast.text}</span>
            <button type="button" aria-label="Dismiss" onClick={() => setToast(null)}>×</button>
          </div>
        )}
      </div>
      {confirmation && (
        <ConfirmDialog request={confirmation} onClose={(ok) => { confirmation.resolve(ok); setConfirmation(null); }} />
      )}
    </ScoutContext.Provider>
  );
}
