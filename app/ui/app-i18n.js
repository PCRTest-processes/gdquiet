// GD Quiet page script: other languages (Settings > Language).
//
// The page is written in English. With another language picked, every piece of text
// on the page is looked up in that language's table as it appears (only English comes
// with GD Quiet: a language's table is downloaded the first time it's picked, see
// app/languages.py, and handed over by get_language_pack):
// the page's own text, text the scripts build, and messages from the app. Anything
// not in the table stays in English. The English is remembered, so switching back
// (or to another language) needs no reload.
//
// Three kinds of entries, all keyed by the English with spaces collapsed:
//   "Save online"                               plain text
//   "Kept on this PC. <0>Save online</0> uploads..."   text with inline parts (bold,
//       code, links...): <n>...</n> is the element's n-th inline child, kept as it is
//       (its clicks and id) with its text translated; <n/> is an empty one (a <br>)
//   "Attempt {0} · {1}"                         a pattern: {n} is any text, kept
//
// A text that's longer in that language than the button or label it's on has a second
// entry, "Unmute & undeafen all|short": the same in fewer words. Settings > Language >
// Long texts picks which ones show (the shorter ones, unless the player wants them whole).

const I18N_ATTRS = ["placeholder", "title", "aria-label"];
const I18N_INLINE = new Set(["B", "STRONG", "I", "EM", "CODE", "KBD", "A", "SPAN", "SMALL", "BUTTON", "BR", "U", "SUP"]);
const I18N_SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "PRE", "svg"]);
const I18N_SHORT = "|short";
// The languages there are (Settings > Language): filled in from the app (languages.py).
let I18N_LANGS = { en: "English", es: "Español", pt: "Português (Brasil)" };
let I18N_LOCALES = { en: undefined, es: "es", pt: "pt-BR" };
// Downloaded tables the page has loaded: code -> {version, strings, shorter (it has shorter texts)}.
const I18N_PACKS = {};

let i18nLang = "en";
let i18nShort = true;        // the shorter texts, where a language has them (Long texts)
let i18nTable = null;        // { text: Map, rich: Map, pats: [{re, lit, out}] } for i18nLang
let i18nObserver = null;
const i18nText = new WeakMap();   // text node -> [english, what was set]
const i18nAttr = new WeakMap();   // element -> {attr: [english, what was set]}
const i18nRich = new WeakMap();   // element -> {key, kids, set}

function i18nNorm(s) {
  return String(s).replace(/\s+/g, " ").trim();
}

function i18nData(lang) {
  const pack = I18N_PACKS[lang];
  return pack && pack.strings ? pack.strings : null;
}

function i18nBuild(data, short = false) {
  const text = new Map(), rich = new Map(), pats = [];
  for (const [k, whole] of Object.entries(data || {})) {
    if (typeof whole !== "string" || !whole || k.endsWith(I18N_SHORT)) continue;
    const v = (short && data[k + I18N_SHORT]) || whole;
    if (/\{\d+\}/.test(k)) {
      const parts = k.split(/(\{\d+\})/);
      const lit = parts.filter((p, i) => i % 2 === 0).join("");
      // A pattern with hardly any words ("{0}s", "{0} to {1}") would match whole sentences:
      // its blanks only take numbers ("12s", "62 to 78").
      const blank = (lit.match(/[A-Za-z]/g) || []).length < 3 ? "([-+]?[\\d.,:]+)" : "(.+?)";
      const src = parts.map((p, i) => (i % 2 ? blank : p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))).join("");
      const order = parts.filter((p, i) => i % 2).map((p) => Number(p.slice(1, -1)));
      // Which blanks aren't introduced by ":" or a quote (those take any text, like a reason).
      const open = order.map((_n, i) => !/[:"“(]\s*$/.test(parts[i * 2]));
      pats.push({ re: new RegExp("^" + src + "$"), lit: lit.length, order, open, out: v, head: parts[0] });
    } else if (/<\d+\/?>/.test(k)) {
      rich.set(k, v);
    } else {
      text.set(k, v);
    }
  }
  pats.sort((a, b) => b.lit - a.lit);   // the most specific pattern wins
  return { text, rich, pats };
}

// English text -> the table's, or null. Pattern pieces that are table entries are translated too.
function i18nLookup(english) {
  const t = i18nTable;
  if (!t) return null;
  const key = i18nNorm(english);
  if (!key || !/[A-Za-z]/.test(key)) return null;
  const direct = t.text.get(key);
  if (direct !== undefined) return direct;
  for (const p of t.pats) {
    if (p.head && !key.startsWith(p.head)) continue;
    const m = p.re.exec(key);
    if (!m) continue;
    const vals = {};
    let half = false;
    p.order.forEach((n, i) => {
      const v = m[i + 1];
      vals[n] = t.text.get(v) !== undefined ? t.text.get(v) : v;
      if (vals[n] === v && p.open[i] && /[.:!?;]\s+\S+\s+\S/.test(v)) half = true;
    });
    // A blank for a name or a number that swallowed the rest of a longer message
    // ("Copied {0}" on "Copied 7: send it to your friends."): not this pattern.
    if (half) continue;
    return p.out.replace(/\{(\d+)\}/g, (_x, n) => (vals[n] !== undefined ? vals[n] : ""));
  }
  return null;
}

function i18nSetText(node) {
  const seen = i18nText.get(node);
  let english = node.data;
  if (seen) {
    if (node.data === seen[1]) return;      // what we set: nothing new
    english = node.data;                    // the page changed it since
  }
  const found = i18nLookup(english);
  if (found === null) {
    if (seen) i18nText.delete(node);
    return;
  }
  const lead = english.match(/^\s*/)[0], trail = english.match(/\s*$/)[0];
  const out = lead + found + trail;
  i18nText.set(node, [english, out]);
  if (node.data !== out) node.data = out;
}

// Is `text` what `el` has already, or what its text was translated from?
function i18nIsSet(el, text) {
  const node = el.firstChild;
  if (!node) return !text;
  if (node.nextSibling || node.nodeType !== 3) return false;
  const seen = i18nText.get(node);
  return (seen && node.data === seen[1] ? seen[0] : node.data) === text;
}

// Every refresh (several a second) sets all of its texts again, nearly always to what they are already. The browser
// goes over the whole page for that all the same, and a translated one is looked up again: on every tab, and in
// every add-on, a text only counts as set when it's another one. (From app-start.js, once.)
function i18nSkipSame() {
  const own = Object.getOwnPropertyDescriptor(Node.prototype, "textContent");
  Object.defineProperty(Element.prototype, "textContent", {
    configurable: true,
    enumerable: true,
    get() { return own.get.call(this); },
    set(value) {
      const text = value === null || value === undefined ? "" : String(value);
      if (!i18nIsSet(this, text)) own.set.call(this, text);
    },
  });
}

function i18nSetAttrs(el) {
  for (const name of I18N_ATTRS) {
    if (!el.hasAttribute(name)) continue;
    const now = el.getAttribute(name);
    const memo = i18nAttr.get(el) || {};
    const seen = memo[name];
    if (seen && now === seen[1]) continue;
    const found = i18nLookup(now);
    if (found === null) {
      if (seen) delete memo[name];
      continue;
    }
    memo[name] = [now, found];
    i18nAttr.set(el, memo);
    if (now !== found) el.setAttribute(name, found);
  }
}

// An element whose text runs around inline parts ("Kept on this PC. <b>Save online</b> ..."):
// its key, or null if it isn't one.
function i18nRichKey(el) {
  let hasText = false, hasEl = false, n = 0, key = "";
  for (const c of el.childNodes) {
    if (c.nodeType === 3) {
      if (c.data.trim()) hasText = true;
      key += c.data;
    } else if (c.nodeType === 1) {
      if (!I18N_INLINE.has(c.tagName)) return null;
      if (c.tagName === "BUTTON" && !c.classList.contains("link-btn")) return null;
      if ([...c.childNodes].some((g) => g.nodeType !== 3)) return null;
      hasEl = true;
      key += c.tagName === "BR" ? `<${n}/>` : `<${n}>${c.textContent}</${n}>`;
      n += 1;
    } else if (c.nodeType !== 8) {
      return null;
    }
  }
  return hasText && hasEl ? i18nNorm(key) : null;
}

function i18nRebuild(el, kids, text) {
  const parts = [];
  const re = /<(\d+)>([\s\S]*?)<\/\1>|<(\d+)\/>/g;
  let at = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > at) parts.push(document.createTextNode(text.slice(at, m.index)));
    const kid = kids[Number(m[1] !== undefined ? m[1] : m[3])];
    if (kid) {
      if (m[1] !== undefined && kid.textContent !== m[2]) kid.textContent = m[2];
      parts.push(kid);
    }
    at = re.lastIndex;
  }
  if (at < text.length) parts.push(document.createTextNode(text.slice(at)));
  el.replaceChildren(...parts);
}

function i18nTryRich(el) {
  let memo = i18nRich.get(el);
  if (memo && i18nNorm(el.textContent) !== memo.set) {
    i18nRich.delete(el);   // the page changed it since: start from what's there now
    memo = null;
  }
  const english = memo ? memo.key : i18nRichKey(el);
  if (!english) return false;
  const out = i18nTable ? i18nTable.rich.get(english) : undefined;
  if (out === undefined) return false;
  if (memo && memo.applied === out) return true;
  const kids = memo ? memo.kids : [...el.children];
  i18nRebuild(el, kids, out);
  i18nRich.set(el, { key: english, kids, set: i18nNorm(el.textContent), applied: out });
  return true;
}

function i18nWalk(root) {
  if (!root) return;
  if (root.nodeType === 3) {
    if (!(root.parentNode && I18N_SKIP.has(root.parentNode.tagName))) i18nSetText(root);
    return;
  }
  if (root.nodeType !== 1 && root.nodeType !== 11) return;
  if (root.nodeType === 1) {
    if (root.hasAttribute("data-no-i18n")) return;
    if (root.tagName === "TEXTAREA") i18nSetAttrs(root);   // (its hint, never what's typed in it)
    if (I18N_SKIP.has(root.tagName)) return;
    i18nSetAttrs(root);
    if (i18nTryRich(root)) return;
  }
  for (const c of [...root.childNodes]) i18nWalk(c);
}

// Everything back to the English it was.
function i18nRestore(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  const rich = [];
  for (let n = walker.currentNode; n; n = walker.nextNode()) {
    if (n.nodeType === 3) {
      const seen = i18nText.get(n);
      if (seen && n.data === seen[1]) n.data = seen[0];
      i18nText.delete(n);
    } else {
      const memo = i18nAttr.get(n);
      if (memo) {
        for (const [name, [english, set]] of Object.entries(memo)) if (n.getAttribute(name) === set) n.setAttribute(name, english);
        i18nAttr.delete(n);
      }
      if (i18nRich.has(n)) rich.push(n);
    }
  }
  rich.forEach((el) => {
    const memo = i18nRich.get(el);
    i18nRebuild(el, memo.kids, memo.key);
    i18nRich.delete(el);
  });
}

// In a part that's kept as it is (data-no-i18n: names, what was typed, the console's answers)?
function i18nKept(node) {
  const el = node.nodeType === 1 ? node : node.parentElement;
  return Boolean(el && el.closest("[data-no-i18n]"));
}

function i18nObserve() {
  if (i18nObserver) return;
  i18nObserver = new MutationObserver((list) => {
    if (i18nLang === "en") return;
    for (const m of list) {
      if (i18nKept(m.target)) continue;
      if (m.type === "childList") {
        m.addedNodes.forEach((n) => i18nWalk(n));
        // Text added next to inline parts: the parent may be a whole sentence now.
        if (m.target.nodeType === 1 && !i18nRich.has(m.target) && i18nRichKey(m.target)) i18nTryRich(m.target);
      } else if (m.type === "characterData") {
        const p = m.target.parentNode;
        if (p && !I18N_SKIP.has(p.tagName)) i18nSetText(m.target);
      } else if (m.type === "attributes") {
        i18nSetAttrs(m.target);
      }
    }
  });
  i18nObserver.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: I18N_ATTRS });
}

function i18nApply(lang, force = false) {
  const want = I18N_LANGS[lang] && (lang === "en" || i18nData(lang)) ? lang : "en";
  if (want === i18nLang && !force) return;
  if (i18nLang !== "en") i18nRestore(document.body);
  i18nLang = want;
  i18nTable = want === "en" ? null : i18nBuild(i18nData(want), i18nShort);
  document.documentElement.lang = I18N_LOCALES[want] || want;
  document.documentElement.classList.toggle("full-texts", want !== "en" && !i18nShort);
  try { localStorage.setItem("gdq-lang", want); } catch (_) {}
  if (want !== "en") {
    i18nWalk(document.body);
    i18nObserve();
  }
}

// At load: the last language used, before the app answers (no English flash).
function i18nStart() {
  let lang = "en";
  try { lang = localStorage.getItem("gdq-lang") || "en"; } catch (_) {}
  i18nApply(lang);
}

// Dates and numbers in the language picked (English: as Windows writes them).
function i18nLocale() {
  return i18nLang === "en" ? undefined : I18N_LOCALES[i18nLang] || i18nLang;
}

// Text for code that needs a string itself (not on the page yet): t("Saved").
function t(english) {
  const found = i18nLang === "en" ? null : i18nLookup(english);
  return found === null ? english : found;
}

// The table for `lang`, from the app (it's on this PC once downloaded). True if it's loaded
// and new (a different version than the one the page had).
let i18nLoading = "";
async function i18nLoadPack(lang, version) {
  if (lang === "en" || i18nLoading === lang) return false;
  const have = I18N_PACKS[lang];
  if (have && have.version === version) return false;
  const a = api();
  if (!a || !a.get_language_pack) return false;
  i18nLoading = lang;
  try {
    const pack = await a.get_language_pack(lang);
    if (!pack || !pack.strings) return false;
    I18N_PACKS[lang] = { version: pack.version || "", strings: pack.strings,
      shorter: Object.keys(pack.strings).some((k) => k.endsWith(I18N_SHORT)) };
    return true;
  } catch (_) {
    return false;
  } finally {
    i18nLoading = "";
  }
}

// Before the page is first drawn: load the table of the language picked, so it opens in it.
async function languagePreload(state) {
  const cfg = (state && state.cfg) || {};
  const info = (state && state.language_pack) || {};
  languageList(info);
  const lang = typeof cfg.language === "string" ? cfg.language : "";
  if (lang && lang !== "en" && info.status === "ready") await i18nLoadPack(lang, info.version || "");
}

// The languages GD Quiet has (from languages.py), in Settings > Language's list.
function languageList(info) {
  const list = Array.isArray(info.languages) ? info.languages : [];
  if (!list.length) return;
  I18N_LANGS = Object.fromEntries(list.map((l) => [l.code, l.name]));
  I18N_LOCALES = Object.fromEntries(list.map((l) => [l.code, l.locale]));
  const sel = $("set-language");
  const sig = list.map((l) => l.code).join(",");
  if (sel && sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.replaceChildren(...list.map((l) => {
      const o = document.createElement("option");
      o.value = l.code;
      o.textContent = l.name;
      return o;
    }));
  }
}

// Settings > Language, and the one-time offer when Windows is in a language GD Quiet has.
function renderLanguage(state) {
  const cfg = state.cfg || {};
  const info = state.language_pack || {};
  languageList(info);
  const lang = typeof cfg.language === "string" ? cfg.language : "";
  const want = lang || "en";
  if (want !== "en" && info.status === "ready") {
    i18nLoadPack(want, info.version || "").then((fresh) => { if (fresh) { i18nApply(want, true); renderLongTexts(want); } });
  }
  const short = cfg.long_texts !== "full";
  const changed = short !== i18nShort;
  i18nShort = short;
  i18nApply(want, changed);
  renderLongTexts(want);
  const sel = $("set-language");
  if (sel && document.activeElement !== sel) sel.value = want;
  const status = $("lang-status");
  if (status) {
    const name = I18N_LANGS[want] || want;
    let text = "";
    if (want === "en") text = t("Other languages are downloaded when you pick them: only the one you pick, kept on this PC.");
    else if (info.status === "downloading") text = t("Downloading {0}…").replace("{0}", name);
    else if (info.status === "failed") text = info.error || t("Couldn't download it.");
    else text = t("{0} is downloaded on this PC.").replace("{0}", name);
    if (status.textContent !== text) status.textContent = text;
    status.classList.toggle("bad", info.status === "failed");
    $("lang-retry").hidden = info.status !== "failed";
  }
  const offer = $("lang-offer");
  const win = state.windows_language || "";
  const words = { es: ["GD Quiet está disponible en español.", "Usar español", "No, gracias"],
    pt: ["O GD Quiet está disponível em português.", "Usar português", "Não, obrigado"] }[win];
  const show = !lang && win !== "en" && Boolean(I18N_LANGS[win]) && Boolean(words);
  offer.classList.toggle("show", show);
  if (show && offer.dataset.lang !== win) {
    offer.dataset.lang = win;
    // Written in that language already: kept out of translating.
    $("lang-offer-txt").textContent = words[0];
    $("lang-offer-yes").textContent = words[1];
    $("lang-offer-no").textContent = words[2];
  }
}

// Settings > Language > Long texts: only for a language that has shorter texts.
function renderLongTexts(lang) {
  const row = $("long-texts-row"), sel = $("set-long-texts");
  if (!row || !sel) return;
  row.hidden = !(I18N_PACKS[lang] && I18N_PACKS[lang].shorter);
  if (document.activeElement !== sel) sel.value = i18nShort ? "short" : "full";
}

function languageBind() {
  $("set-language").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("language", $("set-language").value));
    flashSaved();
  });
  $("set-long-texts").addEventListener("change", async () => {
    await mutate((a) => a.set_setting("long_texts", $("set-long-texts").value));
    flashSaved();
  });
  $("lang-retry").addEventListener("click", () => mutate((a) => a.retry_language_download()));
  $("lang-offer-yes").addEventListener("click", () => mutate((a) => a.set_setting("language", $("lang-offer").dataset.lang || "en")));
  $("lang-offer-no").addEventListener("click", () => mutate((a) => a.set_setting("language", "en")));
}
