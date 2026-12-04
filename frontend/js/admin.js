// Admin-only tabs: audit log, import rejects, report downloads.
const loaded = new Set();
const paged = (box, pagerEl, path, cols, extra = () => "") => async function go(page = 1) {
  try {
    const r = await api(`${path}?page=${page}&size=20${extra()}`);
    box.replaceChildren(
      r.data.length
        ? h("table", {},
            h("thead", {}, h("tr", {}, cols.map(c => h("th", {}, c[0])))),
            h("tbody", {}, r.data.map(row => h("tr", {}, cols.map(c => h("td", {}, c[1](row)))))))
        : h("div", { class: "empty" }, "Nothing to show yet."));
    pager(pagerEl, r, go);
  } catch (ex) { box.replaceChildren(h("div", { class: "error" }, ex.message)); }
};

const auditGo = paged($("#audit-box"), $("#audit-pager"), "/audit-log", [
  ["When", r => fmtDate(r.when)], ["Who", r => r.who], ["Action", r => r.action],
  ["Student", r => r.student_id || "-"], ["Office", r => r.office || "-"], ["Detail", r => r.detail || ""]]);

const rejectGo = paged($("#rejects-box"), $("#rejects-pager"), "/imports/rejects", [
  ["Logged", r => fmtDate(r.logged_at)], ["Source", r => r.source], ["File", r => r.source_file],
  ["Position", r => r.position], ["Student", r => r.student_id || "-"], ["Reasons", r => r.reasons.join(", ")]],
  () => $("#rej-source").value ? "&source=" + $("#rej-source").value : "");
$("#rej-source").addEventListener("change", () => rejectGo(1));

// ---- verify tab: camera opens by default, "Enter code instead" uses a dialog
const codeDlg = $("#code-dlg");
$("#code-btn").addEventListener("click", () => {
  $("#slip-token").value = "";
  codeDlg.showModal();
  $("#slip-token").focus();
});
$("#code-cancel").addEventListener("click", () => codeDlg.close());
$("#verify-btn").addEventListener("click", () => codeDlg.close());   // result shows in #verify-out

const starters = {
  audit: () => auditGo(1),
  rejects: () => rejectGo(1),
};

document.querySelectorAll("[data-tab]").forEach(btn => btn.addEventListener("click", () => {
  document.querySelectorAll("[data-tab]").forEach(b => {
    const on = b === btn;
    b.setAttribute("aria-selected", on);
    $("#tab-" + b.dataset.tab).hidden = !on;
  });
  const t = btn.dataset.tab;
  if (starters[t] && !loaded.has(t)) { loaded.add(t); starters[t](); }
}));

// Reports need the login token, so fetch them here and save the result as a file.
document.querySelectorAll("[data-fmt]").forEach(btn => btn.addEventListener("click", async () => {
  const fmt = btn.dataset.fmt, out = $("#report-out");
  out.textContent = "Preparing...";
  try {
    const res = await api("/reports/clearance?format=" + fmt, { raw: true });
    const url = URL.createObjectURL(await res.blob());
    const a = h("a", { href: url, download: `clearance_report.${fmt}` });
    document.body.append(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
    out.textContent = "Downloaded " + fmt.toUpperCase() + " report.";
  } catch (ex) { out.replaceChildren(h("div", { class: "error" }, ex.message)); }
}));