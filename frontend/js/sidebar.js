(function () {
  const body = document.body;
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const toggle = document.getElementById("sidebar-toggle");
  const mobile = window.matchMedia("(max-width: 768px)");
  const KEY = "sidebar-collapsed";

  function isOpen() {
    return mobile.matches
      ? body.classList.contains("sidebar-open")
      : !body.classList.contains("sidebar-collapsed");
  }

  function sync() {
    toggle.setAttribute("aria-expanded", String(isOpen()));
  }

  function setOpen(open) {
    if (mobile.matches) {
      body.classList.toggle("sidebar-open", open);
    } else {
      body.classList.toggle("sidebar-collapsed", !open);
      try { localStorage.setItem(KEY, open ? "0" : "1"); } catch { /* storage unavailable */ }
    }
    sync();
  }

  // Restore the saved desktop preference
  try {
    if (localStorage.getItem(KEY) === "1" && !mobile.matches) {
      body.classList.add("sidebar-collapsed");
    }
  } catch { /* ignore */ }

  toggle.addEventListener("click", () => setOpen(!isOpen()));
  backdrop.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && mobile.matches && isOpen()) setOpen(false);
  });

  // On mobile, close the drawer after choosing a tab
  sidebar.addEventListener("click", (e) => {
    if (mobile.matches && e.target.closest("[role='tab']")) setOpen(false);
  });

  mobile.addEventListener("change", () => {
    body.classList.remove("sidebar-open");
    sync();
  });

  sync();
})();