// GD Quiet page script: the additional terms (plugtopower.com/gdquiet/terms): the note at the top while there
// are new ones, and the dialog to read them and agree. What they say is only ever text, never a part of the page.

let termsShown = [];   // the ids of the ones in the dialog

function termsNote(state) {
  const titles = state.terms_new || [], what = titles.join(" · ");
  $("terms-banner").classList.toggle("show", titles.length > 0);
  if ($("terms-banner-what").textContent !== what) $("terms-banner-what").textContent = what;
}

async function termsOpen() {
  const { terms } = await api().get_terms();
  if (!terms.length) return;
  termsShown = terms.map((x) => x.id);
  const own = (tag, text) => { const e = hrEl(tag, text); e.dataset.noI18n = ""; return e; };   // (they're in English, whatever GD Quiet's language)
  const day = (date) => new Date(`${date}T00:00`).toLocaleDateString(i18nLocale(), { year: "numeric", month: "long", day: "numeric" });
  $("terms-list").replaceChildren(...terms.flatMap((x) => [own("h3", x.title), hrEl("p", `Applies from ${day(x.date)}`, "bgd-ver"),
    ...x.text.map((part) => (part.startsWith("- ") ? own("li", part.slice(2)) : own("p", part)))]));
  $("terms-modal").hidden = false;
  $("terms-list").scrollTop = 0;
  $("terms-list").focus();   // (so the keys scroll it)
}

function termsBind() {
  const close = () => { $("terms-modal").hidden = true; };
  $("terms-banner-read").addEventListener("click", termsOpen);
  $("terms-ok").addEventListener("click", async () => {
    await mutate((a) => a.accept_terms(termsShown)).then(flashSaved);
    close();
  });
  for (const id of ["terms-x", "terms-later"]) $(id).addEventListener("click", close);
  for (const id of ["terms-all", "trouble-terms-btn"]) $(id).addEventListener("click", () => api() && api().open_url("https://plugtopower.com/gdquiet/terms"));
  $("terms-modal").addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
}
