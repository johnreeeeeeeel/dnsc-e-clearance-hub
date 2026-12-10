// Shared by staff.html and admin.html: clearance table, sign off / hold, slip verification.
const OFFICE_NAMES = { REGISTRAR: "Registrar", LIBRARY: "Library", ACCOUNTING: "Accounting", STUDENT_AFFAIRS: "Student Affairs" };
const state = { page: 1, size: 20 };
const officeSel = $("#f-office"), statusSel = $("#f-status");
const showError = (m) => { $("#general-error").textContent = m || ""; };
if (me.role === "staff") $("#heading").textContent = "Clearance - " + (OFFICE_NAMES[me.office] || me.office);

async function load(page = 1) {
  state.page = page;
  const q = new URLSearchParams({ page, size: state.size });
  if (officeSel && officeSel.value) q.set("office", officeSel.value);
  if (statusSel.value) q.set("status", statusSel.value);
  try {
    const r = await api("/clearance?" + q);
    showError("");
    $("#rows").replaceChildren(...r.data.map(row));
    $("#empty").hidden = r.data.length > 0;
    pager($("#pager"), r, load);
  } catch (ex) { showError(ex.message); }
}

function row(r) {
  const isHold = r.status === "HOLD";
  return h("tr", {},
    h("td", {}, h("strong", {}, r.name), h("br"), r.student_id),
    h("td", {}, OFFICE_NAMES[r.office]),
    h("td", {}, badge(r.status)),
    h("td", {}, r.reason),
    h("td", {}, fmtDate(r.updated_at), r.updated_by ? h("br") : null, r.updated_by || ""),
    h("td", {}, h("button", { class: "btn btn-sm " + (isHold ? "btn-primary" : "btn-danger"), onclick: () => openAction(r) }, h("i", { class: isHold ? "fa-solid fa-check" : "fa-solid fa-ban" }), isHold ? " Clear" : " Hold")));
}

// ---- sign off / hold dialog
const dlg = $("#dlg");
let pending = null;
function openAction(r) {
  const hold = r.status === "CLEARED";
  pending = { r, hold };
  $("#dlg-title").textContent = (hold ? "Hold: " : "Clear: ") + r.name + " (" + OFFICE_NAMES[r.office] + ")";
  $("#dlg-label").textContent = hold ? "Reason for the hold (3 to 200 characters)" : "Note (optional)";
  $("#dlg-ok").textContent = hold ? "Hold" : "Clear";
  $("#dlg-ok").className = hold ? "danger" : "";
  $("#dlg-text").value = ""; $("#dlg-error").textContent = "";
  dlg.showModal();
}
$("#dlg-cancel").addEventListener("click", () => dlg.close());
$("#dlg-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const { r, hold } = pending, text = $("#dlg-text").value.trim();
  if (hold && text.length < 3) { $("#dlg-error").textContent = "Enter a reason of at least 3 characters."; return; }
  try {
    await api(`/clearance/${r.student_id}/${r.office}/${hold ? "hold" : "signoff"}`,
      { method: "POST", body: hold ? { reason: text } : { note: text } });
    dlg.close();
    load(state.page);
  } catch (ex) { $("#dlg-error").textContent = ex.message; }
});

// ---- slip verification
const verdict = (ok, title, lines) =>
  h("div", { class: "verify-result " + (ok ? "valid" : "invalid") },
    h("i", { class: ok ? "fa-solid fa-circle-check" : "fa-solid fa-circle-xmark" }),
    h("div", {},
      h("strong", {}, title),
      ...lines.map(t => h("p", {}, t))));

$("#verify-btn").addEventListener("click", async () => {
  const out = $("#verify-out");
  const value = $("#slip-token").value.trim();
  if (!value) {
    out.replaceChildren(h("div", { class: "general-error" }, "Enter the short code or paste the slip token first."));
    return;
  }
  const compact = value.replace(/\s+/g, "");
  const isCode = /^[A-Za-z2-7]{4}-[A-Za-z2-7]{4}-[A-Za-z2-7]{4}$/.test(compact);
  try {
    const r = await api("/slip/verify", {
      method: "POST",
      body: isCode ? { code: compact } : { token: value },
    });
    out.replaceChildren(r.valid
      ? verdict(true, "Valid slip", [
          r.name,
          `${r.student_id} · ${r.program}, year ${r.year_level}`,
          "Expires " + fmtDate(r.expires_at)])
      : verdict(false, "Not valid", [r.message]));
  } catch (ex) {
    out.replaceChildren(h("div", { class: "general-error" }, ex.message));
  }
});

if (officeSel) officeSel.addEventListener("change", () => load(1));
statusSel.addEventListener("change", () => load(1));
load(1);

// ---- staff only: tab switching and the "Enter code instead" dialog (admin.js does this for admins)
if (me.role === "staff") {
  document.querySelectorAll("[data-tab]").forEach(btn => btn.addEventListener("click", () => {
    document.querySelectorAll("[data-tab]").forEach(b => {
      const on = b === btn;
      b.setAttribute("aria-selected", on);
      $("#tab-" + b.dataset.tab).hidden = !on;
    });
  }));

  const codeDlg = $("#code-dlg");
  $("#code-btn").addEventListener("click", () => {
    $("#slip-token").value = "";
    codeDlg.showModal();
    $("#slip-token").focus();
  });
  $("#code-cancel").addEventListener("click", () => codeDlg.close());
  $("#verify-btn").addEventListener("click", () => codeDlg.close());
}