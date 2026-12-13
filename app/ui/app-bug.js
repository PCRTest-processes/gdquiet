// GD Quiet page script: Report a bug (Settings), a dialog with screenshots and diagnostics.

const BUG_MAX_SHOTS = 4;
const BUG_MAX_SIDE = 2560;                    // bigger screenshots are scaled down to this
const BUG_KEEP_BYTES = 2.5 * 1024 * 1024;     // smaller ones go as they are
const BUG_MAX_BYTES = 4 * 1024 * 1024;        // what GD Quiet's server takes for one
let bugShots = [];                            // data: URLs, as they'll be sent
let bugSending = false;
let bugReturnFocus = null;

function bugModalOpen() {
  return !$("bug-modal").hidden;
}

function bugOpen() {
  bugReturnFocus = document.activeElement;
  $("bug-modal").hidden = false;
  $("bug-status").textContent = "";
  $("bug-status").classList.remove("ok");
  setTimeout(() => $("bug-summary").focus(), 0);
}

function bugClose() {
  if (bugSending) return;
  $("bug-modal").hidden = true;
  if (bugReturnFocus && bugReturnFocus.focus) bugReturnFocus.focus();
}

function bugSetDiag(on) {
  const tog = $("bug-diag");
  tog.classList.toggle("on", on);
  tog.setAttribute("aria-checked", on ? "true" : "false");
  $("bug-preview-btn").disabled = !on;
  if (!on) bugHidePreview();
}

function bugHidePreview() {
  $("bug-preview").hidden = true;
  $("bug-preview").textContent = "";
  $("bug-preview-btn").textContent = "See what's sent";
}

function bugReset() {
  ["bug-summary", "bug-details", "bug-steps", "bug-contact"].forEach((id) => ($(id).value = ""));
  $("bug-kind").value = "bug";
  $("bug-often").value = "";
  bugShots = [];
  bugRenderShots();
  bugSetDiag(true);   // every new report starts with diagnostics on
}

function bugRenderShots() {
  const box = $("bug-shots");
  box.querySelectorAll(".bug-shot").forEach((n) => n.remove());
  const add = $("bug-add");
  bugShots.forEach((url, i) => {
    const item = document.createElement("div");
    item.className = "bug-shot";
    const img = document.createElement("img");
    img.src = url;
    img.alt = `Screenshot ${i + 1}`;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "bug-shot-x";
    del.setAttribute("aria-label", `Remove screenshot ${i + 1}`);
    del.innerHTML = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg>';
    del.addEventListener("click", () => {
      bugShots.splice(i, 1);
      bugRenderShots();
    });
    item.appendChild(img);
    item.appendChild(del);
    box.insertBefore(item, add);
  });
  add.hidden = bugShots.length >= BUG_MAX_SHOTS;
}

function bugReadDataUrl(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

function bugLoadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("not an image"));
    img.src = url;
  });
}

// A screenshot as it'll be sent: as it is when it's small enough, else scaled down
// (PNG keeps text sharp; JPEG when PNG is still too big).
async function bugPrepareShot(file) {
  const original = await bugReadDataUrl(file);
  if (file.type === "image/gif") return file.size <= BUG_MAX_BYTES ? original : "";   // re-drawing would stop it moving
  const img = await bugLoadImage(original);
  const side = Math.max(img.naturalWidth, img.naturalHeight);
  if (file.size <= BUG_KEEP_BYTES && side <= BUG_MAX_SIDE) return original;
  const scale = Math.min(1, BUG_MAX_SIDE / side);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  const bytes = (url) => Math.floor((url.length - url.indexOf(",") - 1) * 0.75);
  let out = canvas.toDataURL("image/png");
  for (const quality of [0.9, 0.82, 0.7]) {
    if (bytes(out) <= BUG_KEEP_BYTES) break;
    out = canvas.toDataURL("image/jpeg", quality);
  }
  return bytes(out) <= BUG_MAX_BYTES ? out : "";
}

async function bugAddFiles(files) {
  const images = Array.from(files || []).filter((f) => f && /^image\/(png|jpeg|webp|gif)$/.test(f.type));
  if (!images.length) {
    if (files && files.length) bugStatus("Only PNG, JPEG, WebP or GIF images can be added.");
    return;
  }
  let skipped = 0;
  for (const file of images) {
    if (bugShots.length >= BUG_MAX_SHOTS) {
      skipped += 1;
      continue;
    }
    try {
      const url = await bugPrepareShot(file);
      if (url) bugShots.push(url);
      else skipped += 1;
    } catch (_) {
      skipped += 1;
    }
  }
  bugRenderShots();
  bugStatus(skipped ? `${skipped} image${skipped === 1 ? "" : "s"} couldn't be added (up to ${BUG_MAX_SHOTS}, 4 MB each).` : "");
}

function bugStatus(text, ok = false) {
  $("bug-status").textContent = text;
  $("bug-status").classList.toggle("ok", ok);
}

function bugHasFiles(e) {
  return Boolean(e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files"));
}

async function bugSend() {
  if (bugSending || !api() || !api().send_bug_report) return;
  const summary = $("bug-summary").value.trim();
  if (summary.length < 3) {
    bugStatus("Say what went wrong first (a few words is enough).");
    $("bug-summary").focus();
    return;
  }
  bugSending = true;
  const controls = $("bug-modal").querySelectorAll("input, textarea, select, button");
  controls.forEach((c) => (c.disabled = true));
  bugStatus(bugShots.length ? `Sending (with ${bugShots.length} screenshot${bugShots.length === 1 ? "" : "s"})...` : "Sending...");
  let res = null;
  try {
    res = await api().send_bug_report({
      summary,
      kind: $("bug-kind").value,
      often: $("bug-often").value,
      details: $("bug-details").value,
      steps: $("bug-steps").value,
      contact: $("bug-contact").value,
      diagnostics: $("bug-diag").classList.contains("on"),
      images: bugShots.slice(),
    });
  } catch (_) {
    res = { ok: false, message: "Couldn't send the bug report. Try again in a bit." };
  } finally {
    bugSending = false;
    controls.forEach((c) => (c.disabled = false));
    bugSetDiag($("bug-diag").classList.contains("on"));
    bugRenderShots();
  }
  if (res && res.ok) {
    bugReset();
    bugClose();
    $("report-status").textContent = res.message || "Sent. Thanks!";
    $("report-status").classList.add("ok");
  } else {
    bugStatus((res && res.message) || "Couldn't send the bug report.");
  }
}

function bugBind() {
  $("bug-open-btn").addEventListener("click", bugOpen);
  $("bug-close").addEventListener("click", bugClose);
  $("bug-cancel").addEventListener("click", bugClose);
  $("bug-send").addEventListener("click", bugSend);
  $("bug-modal").addEventListener("mousedown", (e) => {
    if (e.target === $("bug-modal")) bugClose();   // a click outside the dialog (what's typed is kept)
  });
  $("bug-summary").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      $("bug-details").focus();
    }
  });
  $("bug-diag").addEventListener("click", () => bugSetDiag(!$("bug-diag").classList.contains("on")));
  $("bug-preview-btn").addEventListener("click", async () => {
    const pre = $("bug-preview");
    if (!pre.hidden) {
      bugHidePreview();
      return;
    }
    if (!api() || !api().bug_report_diagnostics) return;
    $("bug-preview-btn").textContent = "Loading...";
    try {
      pre.textContent = await api().bug_report_diagnostics();
      pre.hidden = false;
      $("bug-preview-btn").textContent = "Hide it";
    } catch (_) {
      $("bug-preview-btn").textContent = "See what's sent";
    }
  });
  $("bug-add").addEventListener("click", () => $("bug-file").click());
  $("bug-file").addEventListener("change", async (e) => {
    await bugAddFiles(e.target.files);
    e.target.value = "";
  });
  const dialog = $("bug-modal").querySelector(".modal");
  dialog.addEventListener("dragover", (e) => {
    if (!bugHasFiles(e)) return;
    e.preventDefault();
    dialog.classList.add("dropping");
  });
  dialog.addEventListener("dragleave", (e) => {
    if (!dialog.contains(e.relatedTarget)) dialog.classList.remove("dropping");
  });
  dialog.addEventListener("drop", (e) => {
    if (!bugHasFiles(e)) return;
    e.preventDefault();
    dialog.classList.remove("dropping");
    if (!bugSending) bugAddFiles(e.dataTransfer.files);
  });
  // A file dropped anywhere else would open it in place of GD Quiet's page.
  window.addEventListener("dragover", (e) => { if (bugHasFiles(e)) e.preventDefault(); });
  window.addEventListener("drop", (e) => { if (bugHasFiles(e)) e.preventDefault(); });
  // Win+Shift+S, then Ctrl+V: a pasted image is added (pasted text still goes in the box).
  document.addEventListener("paste", (e) => {
    if (!bugModalOpen() || bugSending || !e.clipboardData) return;
    const files = Array.from(e.clipboardData.items || [])
      .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (!files.length) return;
    e.preventDefault();
    bugAddFiles(files);
  });
  document.addEventListener("keydown", (e) => {
    if (!bugModalOpen()) return;
    if (e.key === "Escape") {
      e.preventDefault();
      bugClose();
    } else if (e.key === "Tab") {   // keep the keyboard inside the dialog
      const items = Array.from(dialog.querySelectorAll("input, textarea, select, button")).filter((n) => !n.disabled && !n.hidden && n.offsetParent !== null);
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });
  bugRenderShots();
}
