// GD Quiet page script: Settings > Setup profiles (off until turned on there), and the
// quick switch at the top of the Overview. See app/setup_profiles.py for what a profile keeps.

let setupsSig = "";

function renderSetups(state) {
  const info = state.setups || {};
  const on = Boolean(info.enabled);
  const profiles = Array.isArray(info.profiles) ? info.profiles : [];
  $("setups-box").hidden = !on;
  $("setups-empty").hidden = profiles.length > 0;
  const full = profiles.length >= (info.max || 20);
  $("setup-save-btn").disabled = full;
  $("setup-name").disabled = full;

  // The list (rebuilt only when something in it changed: a row's name box keeps its focus).
  const sig = JSON.stringify([info.active, profiles]);
  if (sig !== setupsSig && !$("setups-list").contains(document.activeElement)) {
    setupsSig = sig;
    $("setups-list").replaceChildren(...profiles.map((p) => setupRow(p, p.id === info.active)));
  }

  // The Overview's switch: shown with the feature on and a profile to switch to.
  const box = $("ov-setup");
  box.hidden = !on || profiles.length === 0;
  const sel = $("ov-setup-sel");
  if (!box.hidden && document.activeElement !== sel) {
    const want = info.active || "";
    const osig = JSON.stringify([want, profiles.map((p) => [p.id, p.name, p.matches])]);
    if (sel.dataset.sig !== osig) {
      sel.dataset.sig = osig;
      const opts = [];
      if (!want) opts.push(setupOption("", t("Choose…")));
      profiles.forEach((p) => {
        const changed = p.id === want && !p.matches;
        opts.push(setupOption(p.id, changed ? t("{0} (changed)").replace("{0}", p.name) : p.name));
      });
      sel.replaceChildren(...opts);
      sel.value = want;
    }
  }
}

function setupOption(value, text) {
  const o = document.createElement("option");
  o.value = value;
  o.textContent = text;
  return o;
}

// (Built in English: the page's translation picks up new rows by itself.)
function setupRow(p, active) {
  const row = document.createElement("div");
  row.className = "setup-row" + (active ? " on" : "");
  const name = document.createElement("input");
  name.className = "inp setup-name";
  name.type = "text";
  name.maxLength = 40;
  name.value = p.name;
  name.setAttribute("aria-label", "Name of the setup profile");
  name.setAttribute("data-no-i18n", "");
  const rename = () => {
    const v = name.value.trim();
    if (v && v !== p.name) mutate((a) => a.rename_setup_profile(p.id, v));
    else name.value = p.name;
  };
  name.addEventListener("change", rename);
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") name.blur(); });
  const badge = document.createElement("span");
  badge.className = "setup-badge";
  badge.textContent = active ? (p.matches ? "In use" : "In use, changed since") : "";
  badge.title = active && !p.matches ? "A setting was changed since you switched to it. Save puts the settings as they are now into it." : "";
  const btns = document.createElement("div");
  btns.className = "row-btns";
  const btn = (text, title, fn, cls = "btn ghost sm") => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.textContent = text;
    if (title) b.title = title;
    b.addEventListener("click", fn);
    return b;
  };
  btns.append(
    btn("Use", "Switch to this setup", () => mutate((a) => a.use_setup_profile(p.id)), active && p.matches ? "btn ghost sm hidden-btn" : "btn primary sm"),
    btn("Save", "Put the settings as they are now into this profile", () => mutate((a) => a.update_setup_profile(p.id))),
    btn("Remove", "", () => mutate((a) => a.delete_setup_profile(p.id))),
  );
  row.append(name, badge, btns);
  return row;
}

function setupsBind() {
  const save = async () => {
    const name = $("setup-name").value.trim();
    if (!name) {
      $("setup-name").focus();
      return;
    }
    const st = await mutate((a) => a.save_setup_profile(name));
    if (st && (st.setups || {}).profiles && st.setups.profiles.some((p) => p.name === name)) $("setup-name").value = "";
  };
  $("setup-save-btn").addEventListener("click", save);
  $("setup-name").addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
  $("ov-setup-sel").addEventListener("change", () => {
    const id = $("ov-setup-sel").value;
    if (id) mutate((a) => a.use_setup_profile(id));
  });
}
