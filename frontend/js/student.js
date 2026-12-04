// Student dashboard: shows own clearance status, deadline, offices and the QR slip.
const me = requireRole("student");
$("#username").textContent = me.username;
$("#user-role").textContent = me.role;
$("#logout-btn").addEventListener("click", () => logout());

function show(d) {
  $("#overall").replaceChildren(h("div", { class: "banner " + d.overall },
    h("h1", {}, d.overall === "CLEARED" ? "You are cleared" : "You are on hold"),
    h("p", {}, d.name + " - " + d.program + ", year " + d.year_level),
    h("p", {}, d.overall_reason)));

  const dl = d.deadline, dlEl = $("#deadline");
  let text = "Clearance deadline: " + new Date(dl.deadline + "T00:00").toLocaleDateString("en-PH", { dateStyle: "long" });
  text += dl.overdue ? " (passed)." : ` (${dl.days_left} day(s) left).`;
  if (!dl.holidays_checked) text += " Holidays could not be checked, so only weekends are skipped.";
  dlEl.textContent = text;

  $("#offices").replaceChildren(...d.offices.map(o => h("li", {},
    h("div", {}, h("strong", {}, o.label), h("small", {}, o.reason)),
    badge(o.status))));

  const btn = $("#slip-btn");
  btn.disabled = d.overall !== "CLEARED";
  $("#slip-note").textContent = d.overall === "CLEARED"
    ? "Show this QR code at each office. It stays valid for 7 days."
    : "Your slip is available once all four offices have cleared you.";
}

$("#slip-btn").addEventListener("click", async () => {
  const out = $("#slip-out"), btn = $("#slip-btn");
  btn.disabled = true;
  try {
    const s = await api("/me/slip");
    const img = h("img", { alt: "QR code of your clearance slip", src: "data:image/svg+xml;charset=utf-8," + encodeURIComponent(s.qr_svg) });
    out.replaceChildren(img, h("p", {}, `Valid for ${Math.round(s.expires_in / 86400)} days.`));
  } catch (ex) {
    out.replaceChildren(h("div", { class: "general-error" }, ex.message));
  }
  btn.disabled = false;
});

api("/me/clearance").then(show).catch(ex => { $("#error").textContent = ex.message; });