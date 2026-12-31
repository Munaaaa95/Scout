import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, plural } from "./api.js";
import { ScoutContext } from "./context.js";
import { ConfirmDialog, Loading, Note } from "./ui.jsx";
import Overview from "./pages/Overview.jsx";
import Jobs from "./pages/Jobs.jsx";
import Applications from "./pages/Applications.jsx";
import Emails from "./pages/Emails.jsx";
import Companies from "./pages/Companies.jsx";
import Profile from "./pages/Profile.jsx";
import Settings from "./pages/Settings.jsx";
import DocumentPage from "./pages/DocumentPage.jsx";

const PAGES = {
  overview: ["Overview", Overview], profile: ["Your CV and details", Profile], jobs: ["Find jobs", Jobs],
  applications: ["Applications", Applications], emails: ["Emails", Emails], companies: ["Companies", Companies],
  settings: ["Settings", Settings],
};
const NEEDS_PROFILE = ["jobs", "applications", "emails", "companies"];
const readRoute = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
export const go = (path) => { window.location.hash = "/" + path; };

export default function App() {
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
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const d = await api(`/profiles/${id}/discovery`);
        if (current.current !== id) return;
        if (d.status === "running") return setDiscovery(d);
        await refresh();
        setToast(d.status === "done" ? { text: `Search finished. ${plural(d.result.matches, "job")} fit you.` } : { text: d.step, error: true });
      } catch { /* Scout may be restarting; try again next time */ }
    }, 3000);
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

  const scout = {
    status, profiles, profileId, profile, tracker, discovery, busy, results, route,
    run, read, refresh, selectProfile, loadProfiles, confirm, notify: (text) => setToast({ text }), ...actions,
  };

  const [name = "overview", arg] = route;
  const isDoc = name === "cv" || name === "letter";
  const active = isDoc ? "applications" : PAGES[name] ? name : "overview";
  const Current = PAGES[active][1];
  const ready = status && profiles && (!profiles.length || (profile && tracker));

  let content;
  if (loadError) content = <Note strong><p>{loadError}</p><button type="button" onClick={start}>Try again</button></Note>;
  else if (!ready) content = <Loading />;
  else if (isDoc && arg) content = <DocumentPage key={name + arg} kind={name} id={arg} />;
  else if (!profile && NEEDS_PROFILE.includes(active)) content = <Overview />;
  else content = <Current key={profileId} />;

  return (
    <ScoutContext.Provider value={scout}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main").focus(); }}>Skip to content</a>
      <div className="shell">
        <aside>
          <a className="brand" href="#/overview">Scout</a>
          <nav aria-label="Main">
            {Object.entries(PAGES).map(([key, [label]]) => (
              <a key={key} href={`#/${key}`} aria-current={active === key ? "page" : undefined}>
                {label}
                {key === "emails" && status?.review_queue > 0 && <span className="count" aria-label={`${status.review_queue} to review`}>{status.review_queue}</span>}
              </a>
            ))}
          </nav>
          {status && (
            <div className="side-status">
              {profiles?.length > 1 && (
                <label>CV in use
                  <select value={profileId || ""} onChange={(e) => run("switch", () => selectProfile(e.target.value))}>
                    {profiles.map((p) => <option key={p.id} value={p.id}>{p.full_name} · {new Date(p.created_at).toLocaleDateString()}</option>)}
                  </select>
                </label>
              )}
              <div>{status.gmail.connected ? "Gmail connected" : <a href="/gmail/connect" target="_blank" rel="noreferrer">Connect Gmail</a>}</div>
              {status.paused && <div><a href="#/settings"><strong>Sending is paused</strong></a></div>}
              <div>{status.auto_send ? <strong>Auto-send is on</strong> : "You approve every email"}</div>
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
