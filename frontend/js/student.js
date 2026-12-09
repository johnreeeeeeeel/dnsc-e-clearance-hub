// Student dashboard: shows own clearance status, deadline, offices and the QR slip.
const me = requireRole("student");
$("#username").textContent = me.username;
$("#user-role").textContent = me.role;
$("#logout-btn").addEventListener("click", () => logout());

function show(d) {
  const cleared = d.overall === "CLEARED";

  $("#overall").replaceChildren(h("div", { class: "overall-banner " + d.overall },
    h("h2", {},
      h("i", { class: cleared ? "fa-solid fa-check" : "fa-solid fa-ban" }),
      " " + (cleared ? "You are cleared" : "You are on hold"))));

  // Deadline: only shown when on hold
  const dl = d.deadline, dlEl = $("#deadline");
  dlEl.parentElement.hidden = cleared;
  if (!cleared) {
    let text = "Clearance deadline: " + new Date(dl.deadline + "T00:00").toLocaleDateString("en-PH", { dateStyle: "long" });
    if (dl.overdue) text += " (passed)";
    if (!dl.holidays_checked) text += ". Holidays could not be checked, so only weekends are skipped.";
    dlEl.textContent = text;
    dlEl.classList.toggle("overdue", dl.overdue);
  }
$("#offices").replaceChildren(
  h("h2", {}, "Offices"),
  h("ul", {},
    ...d.offices.map(o => h("li", {},
      h("strong", {}, o.label),
      h("small", {}, o.reason),
      badge(o.status)))));

  const btn = $("#slip-btn");
  btn.disabled = !cleared;
  $("#slip-note").textContent = cleared
    ? "Show this QR code at each office."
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

api("/me/clearance").then(show).catch(ex => { $("#general-error").textContent = ex.message; });