import { useState } from "react";
import { api, signedOut } from "./api.js";
import { useScout } from "./context.js";
import { Field, TaskButton } from "./ui.jsx";

/** Your account, under Settings: password, signing out and deleting it. */
export default function Account() {
  const { user, run, signOut } = useScout();
  const [f, setF] = useState({ current: "", new: "" });
  const [password, setPassword] = useState("");
  const change = (e) => {
    e.preventDefault();
    run("password", async () => { await api("/auth/password", { method: "PUT", json: f }); setF({ current: "", new: "" }); }, "Password changed. Other browsers are signed out.");
  };
  const remove = (e) => {
    e.preventDefault();
    run("delete-account", async () => { await api("/auth/delete-account", { method: "POST", json: { password } }); signedOut("Your account and everything in it were deleted."); });
  };
  return (
    <section className="panel">
      <div className="section-head">
        <div><h2>Your account</h2><p className="muted">{user.name}, {user.email}</p></div>
        <TaskButton task="sign-out" busyLabel="Signing out…" onClick={signOut}>Sign out</TaskButton>
      </div>
      <details><summary>Change your password</summary>
        <form onSubmit={change}>
          <div className="form-grid">
            <Field label="Current password" required><input required type="password" autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></Field>
            <Field label="New password" required hint="At least 8 characters."><input required type="password" minLength={8} maxLength={200} autoComplete="new-password" value={f.new} onChange={(e) => setF({ ...f, new: e.target.value })} /></Field>
          </div>
          <div><TaskButton task="password" type="submit" className="primary" busyLabel="Saving…">Change password</TaskButton></div>
        </form>
      </details>
      <details><summary>Delete your account</summary>
        <form onSubmit={remove}>
          <p className="muted">This permanently deletes every CV, letter, email, list and setting of yours, and disconnects Gmail. It can't be undone. Emails already sent aren't affected, and Scout's daily backups still hold a copy for up to a month.</p>
          <Field label="Your password" required><input required type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          <div><TaskButton task="delete-account" type="submit" busyLabel="Deleting…">Delete my account and data</TaskButton></div>
        </form>
      </details>
    </section>
  );
}
