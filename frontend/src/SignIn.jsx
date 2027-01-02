import { useEffect, useState } from "react";
import App from "./App.jsx";
import { api, onSignedOut } from "./api.js";
import Home from "./Home.jsx";
import { Field, Loading, Note } from "./ui.jsx";

const place = () => window.location.hash.replace(/^#\/?/, "").split("/")[0];

/** The whole site: the homepage and sign-in until someone is signed in, then Scout as that person. */
export default function Site() {
  const [me, setMe] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [at, setAt] = useState(place);
  useEffect(() => {
    const moved = () => { setAt(place()); if (["", "home", "sign-in", "sign-up"].includes(place())) window.scrollTo(0, 0); };
    window.addEventListener("hashchange", moved);
    return () => window.removeEventListener("hashchange", moved);
  }, []);
  const load = () => { setError(null); return api("/auth/me").then(setMe, (e) => setError(e.message)); };
  useEffect(() => { load(); }, []);
  useEffect(() => onSignedOut((why) => {
    window.location.hash = why ? "/sign-in" : "/home"; // the next person shouldn't land on this one's page
    setNotice(why || null);
    load();
  }), []);

  if (error) return <main className="door"><Note strong><p>{error}</p><button type="button" onClick={load}>Try again</button></Note></main>;
  if (!me) return <main className="door"><Loading /></main>;
  const done = (user) => {
    if (["", "home", "sign-in", "sign-up"].includes(place())) window.location.hash = "/overview"; // otherwise, on to the page they asked for
    setNotice(null); setMe({ ...me, user, first: false });
  };
  if (me.user?.needs_code) return <Confirm user={me.user} onDone={done} onLeave={async () => { await api("/auth/sign-out", { method: "POST" }).catch(() => {}); load(); }} />;
  if (at === "home" || (!me.user && !at)) return <Home me={me} />;
  if (me.user) return <App key={me.user.id} user={me.user} />;
  return <SignIn key={at} start={at === "sign-up" || (me.first && at !== "sign-in") ? "up" : "in"} me={me} notice={notice} onDone={done} />;
}

/** One form at the door: shows its own error, and a spinner while it works. */
function Door({ title, intro, button, onSubmit, children, after }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try { await onSubmit(); } catch (err) { setError(err.message); }
    setBusy(false);
  };
  return (
    <main className="door">
      <a className="door-brand" href="#/home">Scout</a>
      <form onSubmit={submit} className="panel">
        <div><h1>{title}</h1><p className="muted">{intro}</p></div>
        {children}
        {error && <p className="problem" role="alert">{error}</p>}
        <button type="submit" className="primary" disabled={busy}>{busy && <span className="spinner" />}{button}</button>
      </form>
      <p className="door-switch">{after}</p>
    </main>
  );
}

const CodeBox = ({ value, onChange }) => (
  <Field label="Code" required hint="Six digits. It works for 15 minutes. Check your spam folder too.">
    <input required autoFocus inputMode="numeric" autoComplete="one-time-code" pattern="\s*[0-9]{6}\s*" title="The six digits in the email" maxLength={12} value={value} onChange={(e) => onChange(e.target.value)} />
  </Field>
);

function Password({ value, onChange, fresh }) {
  const [show, setShow] = useState(false);
  return (
    <>
      <Field label={fresh ? "Choose a password" : "Password"} required hint={fresh ? "At least 8 characters." : undefined}>
        <input required type={show ? "text" : "password"} minLength={fresh ? 8 : undefined} maxLength={200}
          autoComplete={fresh ? "new-password" : "current-password"} value={value} onChange={(e) => onChange(e.target.value)} />
      </Field>
      <label className="check"><input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} /> Show password</label>
    </>
  );
}

function SignIn({ start, me, notice, onDone }) {
  const [page, setPage] = useState(start); // in, up, forgot, reset
  const [f, setF] = useState({ name: "", email: "", password: "", code: "" });
  const set = (key) => (value) => setF((x) => ({ ...x, [key]: value }));
  const post = (path, json) => api(path, { method: "POST", json });
  const to = (next, label) => <button type="button" onClick={() => setPage(next)}>{label}</button>;
  const email = <Field label="Email" required><input required type="email" autoFocus={page !== "up"} autoComplete="username" value={f.email} onChange={(e) => set("email")(e.target.value)} /></Field>;

  if (page === "up") return (
    <Door key="up" title="Create your account" button="Create account" after={<>Already have an account? {to("in", "Sign in")}</>}
      intro={me.first ? "This is the first account, so it's the owner's, and anything already in Scout on this computer moves into it."
        : me.signups === "invite" ? "Been invited? Fill this in with the same email address you were invited with." : "Your CV, emails and Gmail are only visible to you."}
      onSubmit={async () => onDone(await post("/auth/sign-up", { name: f.name, email: f.email, password: f.password }))}>
      <Field label="Your name" required><input required autoFocus autoComplete="name" maxLength={100} value={f.name} onChange={(e) => set("name")(e.target.value)} /></Field>
      {email}
      <Password fresh value={f.password} onChange={set("password")} />
    </Door>
  );
  if (page === "forgot") return (
    <Door key="forgot" title="Forgot your password?" intro="Scout will email you a code to choose a new one." button="Email me a code" after={to("in", "Back to sign in")}
      onSubmit={async () => { await post("/auth/forgot", { email: f.email }); setF((x) => ({ ...x, password: "", code: "" })); setPage("reset"); }}>{email}</Door>
  );
  if (page === "reset") return (
    <Door key="reset" title="Choose a new password" intro={`If ${f.email} has a Scout account, a code is on its way there.`} button="Save and sign in" after={to("forgot", "Send another code")}
      onSubmit={async () => onDone(await post("/auth/reset", { email: f.email, code: f.code, new: f.password }))}>
      <CodeBox value={f.code} onChange={set("code")} />
      <Password fresh value={f.password} onChange={set("password")} />
    </Door>
  );
  return (
    <Door key="in" title="Sign in" intro="Welcome back." button="Sign in" after={me.signups !== "closed" && <>New to Scout? {to("up", "Create an account")}</>}
      onSubmit={async () => onDone(await post("/auth/sign-in", { email: f.email, password: f.password }))}>
      {notice && <Note><p>{notice}</p></Note>}
      {email}
      <Password value={f.password} onChange={set("password")} />
      {me.mail_on ? <p>{to("forgot", "Forgot your password?")}</p>
        : <details><summary>Forgot your password?</summary><p className="muted">Ask Scout's owner to reset it. On the computer it runs on, they type <code>python -m app.cli reset-password</code> and your email in Scout's folder.</p></details>}
    </Door>
  );
}

function Confirm({ user, onDone, onLeave }) {
  const [code, setCode] = useState("");
  const [said, setSaid] = useState(null);
  const again = async () => {
    setSaid("Sending…");
    try { await api("/auth/send-code", { method: "POST" }); setSaid("A new code is on its way."); } catch (e) { setSaid(e.message); }
  };
  return (
    <Door title="Confirm your email" intro={`Scout sent a code to ${user.email}.`} button="Confirm"
      after={<><button type="button" onClick={again}>Send a new code</button><button type="button" onClick={onLeave}>Use another account</button></>}
      onSubmit={async () => onDone(await api("/auth/verify", { method: "POST", json: { code } }))}>
      <CodeBox value={code} onChange={setCode} />
      {said && <p role="status">{said}</p>}
    </Door>
  );
}
