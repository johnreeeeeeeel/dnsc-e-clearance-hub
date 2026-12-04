// Change this if your API runs somewhere else (see HUB_PORT in .env).
const API = "http://127.0.0.1:5000/api/v1";
const PAGES = { student: "student.html", staff: "staff.html", admin: "admin.html" };

const $ = (sel, root = document) => root.querySelector(sel);

const session = {
  get() { try { return JSON.parse(sessionStorage.getItem("hub")); } catch { return null; } },
  set(v) { sessionStorage.setItem("hub", JSON.stringify(v)); },
  clear() { sessionStorage.removeItem("hub"); },
};

function logout(msg) {
  session.clear();
  location.href = "index.html" + (msg ? "?msg=" + encodeURIComponent(msg) : "");
}

// Call at the top of each dashboard: sends the visitor away if not logged in or wrong role.
function requireRole(...roles) {
  const s = session.get();
  if (!s) { location.replace("index.html"); throw new Error("not logged in"); }
  if (!roles.includes(s.role)) { location.replace(PAGES[s.role]); throw new Error("wrong role"); }
  return s;
}

class ApiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

async function api(path, { method = "GET", body, raw = false } = {}) {
  const s = session.get();
  const headers = {};
  if (s) headers.Authorization = "Bearer " + s.token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(API + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "NETWORK", "Cannot reach the server. Please try again.");
  }
  if (res.status === 401 && s) logout("Your session expired. Please log in again.");
  if (!res.ok) {
    let d = {};
    try { d = await res.json(); } catch { /* not JSON */ }
    throw new ApiError(res.status, d.code, d.error || "Request failed (" + res.status + ")");
  }
  return raw ? res : res.json();
}

// Safe DOM builder: text is always inserted as text, never as HTML.
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}

const badge = (status) => h("span", { class: "badge " + status }, status);
const fmtDate = (iso) => iso ? new Date(iso).toLocaleString("en-PH", { dateStyle: "medium", timeStyle: "short" }) : "-";

function header(title, s) {
  const who = s.role === "staff" ? `${s.username} (staff)` : s.username + " (" + s.role + ")";
  $("#topbar").append(h("strong", {}, title), h("span", {}, who),
    h("button", { class: "ghost small", onclick: () => logout() }, "Log out"));
}

function pager(el, { page, size, total }, go) {
  const pages = Math.max(1, Math.ceil(total / size));
  el.replaceChildren(
    h("span", {}, `${total} record(s), page ${page} of ${pages}`),
    h("div", {},
      h("button", { class: "btn btn-sm btn-primary", disabled: page <= 1, onclick: () => go(page - 1) },
        h("i", { class: "fa-solid fa-chevron-left" }), " Previous"),
      h("button", { class: "btn btn-sm btn-primary", disabled: page >= pages, onclick: () => go(page + 1) },
        "Next ", h("i", { class: "fa-solid fa-chevron-right" }))));
} 