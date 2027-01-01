// Signing out, on purpose or because the session ended, takes the whole site back to the sign-in page.
const signOutListeners = new Set();
export const onSignedOut = (fn) => { signOutListeners.add(fn); return () => signOutListeners.delete(fn); };
export const signedOut = (why) => signOutListeners.forEach((fn) => fn(why));

// Every call to Scout's API goes through here. Failures throw an Error with a readable message.
export async function api(path, { method = "GET", json, body, type } = {}) {
  const headers = {};
  if (json !== undefined) {
    body = JSON.stringify(json);
    headers["Content-Type"] = "application/json";
  } else if (type) headers["Content-Type"] = type;

  let res;
  try {
    res = await fetch(path, { method, headers, body });
  } catch {
    throw new Error("Can't reach Scout. Check your connection, and that Scout is still running.");
  }
  if (res.status === 204) return null;
  const isJson = res.headers.get("content-type")?.includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (res.status === 401 && !path.startsWith("/auth/")) signedOut("You've been signed out. Sign in again to carry on.");
  if (!res.ok) throw Object.assign(new Error(message(data, res)), { needsCv: res.headers.get("x-scout-needs") === "cv" });
  return data;
}

function message(data, res) {
  const detail = data?.detail;
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.at(-1) ?? "Input"}: ${d.msg}`).join("; ");
  if (detail && typeof detail === "object") {
    const failed = (detail.sources || []).filter((s) => !s.ok).map((s) => `${s.source}: ${s.detail}`);
    return [detail.message, ...failed].filter(Boolean).join(" ") || "Something went wrong.";
  }
  return detail || `Scout had a problem (error ${res.status}). Its log shows the details.`;
}

export const when = (iso) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
export const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : "");
export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export const splitList = (text) => text.split(",").map((s) => s.trim()).filter(Boolean);
export const isWeb = (url) => /^https?:\/\//i.test(url || "");

export const PURPOSE = { job: "Job", internship: "Internship", siwes: "SIWES placement" };
export const OUTCOMES = {
  applied: "Applied", replied: "Replied", interview: "Interviewing", offer: "Offer",
  rejected: "Rejected", no_response: "No response", withdrawn: "Withdrawn",
};
