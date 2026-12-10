// Camera scanner for "Verify a clearance slip" (staff.html and admin.html). Put this file in js/.
// Decoder order: the browser's built-in BarcodeDetector, else jsQR (js/jsQR.min.js first, then CDNs).
// The camera only works on https:// or http://localhost / 127.0.0.1, not on file://.
(() => {
  const btn = $("#scan-btn"), video = $("#scan-video"), camSel = $("#scan-camera");
  if (!btn || !video || !camSel) return;
  const out = $("#verify-out"), rescan = $("#rescan-btn"), codeBtn = $("#code-btn");
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const JSQR_SOURCES = ["js/jsQR.min.js",
    "https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js",
    "https://cdnjs.cloudflare.com/ajax/libs/jsQR/1.4.0/jsQR.min.js"];
  const CAMERA_KEY = "scanCamera";
  const LABEL_OFF = '<i class="fa-solid fa-camera"></i> Scan with camera';
  const LABEL_ON = '<i class="fa-solid fa-video-slash"></i> Stop camera';
  let detector = null, stream = null, frame = null, busy = false, run = 0, starting = false;
  try { if ("BarcodeDetector" in window) detector = new BarcodeDetector({ formats: ["qr_code"] }); } catch { detector = null; }

  const say = (msg) => out.replaceChildren(h("div", { class: "general-error" }, msg));  const savedCamera = () => { try { return sessionStorage.getItem(CAMERA_KEY); } catch { return null; } };
  const saveCamera = (id) => { try { sessionStorage.setItem(CAMERA_KEY, id); } catch { /* ignore */ } };

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src; s.onload = resolve;
      s.onerror = () => { s.remove(); reject(new Error(src)); };
      document.head.append(s);
    });
  }

  async function ensureDecoder() {
    if (detector || typeof jsQR !== "undefined") return true;
    for (const src of JSQR_SOURCES) {
      try { await loadScript(src); if (typeof jsQR !== "undefined") return true; } catch { /* try the next one */ }
    }
    return false;
  }

  function stopTracks() {
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = null;
    video.srcObject = null;
  }

  function stop() {
    run++;                                           // ends any running scan loop
    if (frame) cancelAnimationFrame(frame);
    frame = null;
    stopTracks();
    video.hidden = true;
    camSel.hidden = true;
    btn.innerHTML = LABEL_OFF;
  }

  // Open one camera (deviceId) or the default rear camera (no deviceId).
  async function openStream(deviceId) {
    stopTracks();
    stream = await navigator.mediaDevices.getUserMedia(
      { video: deviceId ? { deviceId: { exact: deviceId } } : { facingMode: "environment" } });
    video.srcObject = stream;
    await video.play();
  }

  // Camera names are only available after the user allows camera access.
  async function fillCameras() {
    const cams = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === "videoinput");
    const current = stream && stream.getVideoTracks()[0].getSettings().deviceId;
    camSel.replaceChildren(...cams.map((c, i) =>
      h("option", { value: c.deviceId, selected: c.deviceId === current }, c.label || "Camera " + (i + 1))));
    camSel.hidden = cams.length === 0;
  }

  async function read() {
    if (detector) {
      const codes = await detector.detect(video);
      return codes.length ? codes[0].rawValue : null;
    }
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const code = jsQR(img.data, img.width, img.height, { inversionAttempts: "dontInvert" });
    return code ? code.data : null;
  }

  async function tick(id) {
    if (!stream || id !== run) return;
    if (!busy && video.readyState === video.HAVE_ENOUGH_DATA) {
      busy = true;
      try {
        const text = await read();
        if (text && stream && id === run) {
          $("#slip-token").value = text.trim();
          stop();
          $("#verify-btn").click();               // reuse the normal verify flow in staff.js
          return;
        }
      } catch { /* a bad frame: try the next one */ }
      busy = false;
    }
    if (id === run) frame = requestAnimationFrame(() => tick(id));
  }

  async function start() {
    if (stream || starting) return;                 // already on or opening: do nothing
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)
      return say("This browser cannot use the camera here. Use https:// or http://localhost, or enter the code.");
    starting = true;
    btn.disabled = true;
    try {
      if (!(await ensureDecoder()))
        return say("The QR decoder could not be loaded. Save jsQR.min.js into your js/ folder, or enter the code.");
      try {
        try { await openStream(savedCamera()); }    // the camera chosen earlier, if any
        catch { await openStream(null); }            // it is gone: use the default camera
        await fillCameras();
        video.hidden = false;
        btn.innerHTML = LABEL_ON;
        out.replaceChildren();
        busy = false;
        tick(++run);
      } catch {
        stop();
        say("Cannot open the camera. Allow camera access in the browser, or enter the code instead.");
      }
    } finally {
      btn.disabled = false;
      starting = false;
    }
  }

  camSel.addEventListener("change", async () => {
    if (!stream) return;
    const id = ++run;                                // stop the old loop while the camera switches
    if (frame) cancelAnimationFrame(frame);
    frame = null;
    try {
      await openStream(camSel.value);
      saveCamera(camSel.value);
      busy = false;
      tick(id);
    } catch {
      stop();
      say("Cannot open that camera. Pick another one or enter the code.");
    }
  });

  btn.addEventListener("click", () => (stream ? stop() : start()));

  // "Scan again": visible only while a result is on screen
  if (rescan) {
    new MutationObserver(() => { rescan.hidden = !out.hasChildNodes(); })
      .observe(out, { childList: true });
    rescan.addEventListener("click", () => {
      $("#slip-token").value = "";
      out.replaceChildren();                         // also hides this button
      start();
    });
  }

  // "Enter code instead": free the camera while the dialog is open
  if (codeBtn) codeBtn.addEventListener("click", stop);

  // Admin tabs: always stop when switching, and open the camera whenever Verify is selected
  document.querySelectorAll("[data-tab]").forEach(b => b.addEventListener("click", () => {
    stop();
    if (b.dataset.tab === "verify") start();
  }));

  window.addEventListener("pagehide", stop);
  window.scanner = { start, stop };                  // available to other scripts if needed
})();