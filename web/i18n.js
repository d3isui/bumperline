// Translations for every page (admin, TV page, remote, control panel).
//
// The server puts window.I18N = {lang, locale, langs, cat} into the page: the language chosen on this device (a
// cookie) or else the browser's, and that language's catalog, web/i18n/<lang>.json. A catalog maps English to the
// translation:
//   "Open Bumperline": "Abrir Bumperline"                    exact text
//   "Reading {0} of {1} videos…": "Leyendo {0} de {1} vídeos…"  text with parts that change ({0}, {1}... in any order)
//   "Create the key in Jellyfin: <b>Dashboard → API Keys</b>.": "..."   a whole element, inline markup included
// The pages are written in English; as anything appears on screen (including messages from the server) it's looked
// up and swapped. What isn't in the catalog stays English, so a missing line never breaks anything.
// Elements marked data-noi18n (and code, pre, inputs) are left alone: names of shows, folders and channels must
// never be "translated".
(function () {
  "use strict";
  const I = window.I18N || { lang: "en", locale: "en", langs: { en: "English" }, cat: {} };
  window.I18N = I;
  const norm = (s) => String(s).replace(/\s+/g, " ").trim();
  const exact = new Map(), patterns = [];
  const esc = (s) => s.replace(/[.*+?^$()|[\]\\]/g, "\\$&");
  for (const [k, v] of Object.entries(I.cat || {})) {
    if (!v || k.startsWith("@")) continue;
    const key = norm(k);
    if (/\{\d\}/.test(key)) {
      const order = [];
      const rx = new RegExp("^" + esc(key).replace(/\\?\{(\d)\\?\}/g, (_, n) => { order.push(+n); return "(.+?)"; }) + "$", "s");
      patterns.push({ rx, order, to: v, len: key.length });
    } else exact.set(key, v);
  }
  patterns.sort((a, b) => b.len - a.len);         // the most specific pattern wins
  const active = I.lang !== "en" && (exact.size || patterns.length);
  const COLLECT = (() => { try { return localStorage.getItem("i18n-collect") === "1"; } catch (e) { return false; } })();
  const missing = window.__i18nMissing = new Map();

  function find(key) {
    const hit = exact.get(key);
    if (hit !== undefined) return hit;
    for (const p of patterns) {
      const m = key.match(p.rx);
      if (m) {
        const vals = {};
        p.order.forEach((n, i) => (vals[n] = m[i + 1]));
        return p.to.replace(/\{(\d)\}/g, (_, n) => (vals[n] !== undefined ? tr(vals[n]) : ""));
      }
    }
    return null;
  }
  // "🔒 PIN", "← Bumpers", "(optional)", "guide ·": the words in the middle are what the catalog has
  const AFFIX = /^([^\p{L}\p{N}<{]*?)(\p{L}[^<]*?)([\s·.…)]*)$/u;
  function lookup(text) {
    const key = norm(text);
    if (!key) return null;
    const out = find(key);
    if (out != null) return out;
    const m = key.match(AFFIX);
    if (!m) return null;
    if (m[1]) {                                     // "⬆ Restore from a file…": the catalog has the rest as it is
      const rest = find(key.slice(m[1].length));
      if (rest != null) return m[1] + rest;
    }
    if (!m[3]) return null;
    const core = find(m[2]);
    return core == null ? null : m[1] + core + m[3];
  }
  // a piece of text in the chosen language (unknown text comes back as it is)
  function tr(text) {
    if (!active || text == null) return text;
    const s = String(text);
    if (!/[A-Za-z]/.test(s)) return s;
    const out = lookup(s);
    return out == null ? s : out;
  }
  // for code: t("Saved {0} channels", n) — the catalog entry, with the values put in
  window.t = (text, ...vals) => {
    let s = active ? (lookup(text) ?? text) : text;
    return vals.length ? s.replace(/\{(\d)\}/g, (m, n) => (vals[n] !== undefined ? vals[n] : m)) : s;
  };
  window.tr = tr;

  // ---------------------------------------------------------------------------------------------- collecting
  // (for whoever adds a language: localStorage i18n-collect=1 lists every English line seen in __i18nMissing)
  const NUM = /(?<![\w.])\d[\d,.:]*(?![\w])/g;
  function collect(s, kind) {
    const key = norm(s);
    if (!key || !/[A-Za-z]{2}/.test(key) || key.length > 900) return;
    let i = 0;
    const gen = key.replace(NUM, () => `{${i++}}`);
    if (!exact.has(gen) && !exact.has(key)) missing.set(gen, kind);
  }

  // ---------------------------------------------------------------------------------------------- the page
  const SKIP = new Set(["SCRIPT", "STYLE", "CODE", "PRE", "TEXTAREA", "KBD", "SAMP", "svg", "SVG", "CANVAS", "VIDEO", "NOSCRIPT"]);
  const INLINE = new Set(["B", "STRONG", "I", "EM", "CODE", "A", "BR", "SPAN", "KBD", "SMALL", "U", "SUB", "SUP"]);
  const ATTRS = ["title", "placeholder", "aria-label", "alt", "data-tip"];
  const done = new WeakMap();                       // text node -> the text it was translated to

  function hasMixedInline(el) {
    let text = false, inline = false;
    for (const n of el.childNodes) {
      if (n.nodeType === 3 && n.nodeValue.trim()) text = true;
      else if (n.nodeType === 1) {
        if (!INLINE.has(n.tagName) || n.hasAttribute("data-noi18n") || n.querySelector("input,select,button,textarea")) return false;
        inline = true;
      }
    }
    return text && inline;
  }
  function translateText(node) {
    const v = node.nodeValue;
    if (done.get(node) === v || !/[A-Za-z]/.test(v)) return;
    const out = active ? lookup(v) : null;
    if (out != null) {
      const lead = v.match(/^\s*/)[0], trail = v.match(/\s*$/)[0];
      node.nodeValue = lead + out + trail;
      done.set(node, node.nodeValue);
    } else {
      done.set(node, v);
      if (COLLECT) collect(v, "text");
    }
  }
  function translateAttrs(el) {
    for (const a of ATTRS) {
      const v = el.getAttribute(a);
      if (v && /[A-Za-z]/.test(v) && el.dataset["i18n" + a.replace(/-/g, "")] !== v) {
        const out = active ? lookup(v) : null;
        if (out != null) el.setAttribute(a, out);
        else if (COLLECT) collect(v, "attr");
        el.dataset["i18n" + a.replace(/-/g, "")] = out != null ? out : v;
      }
    }
  }
  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) {
      const p = root.parentElement;
      if (p && !p.closest("[data-noi18n]") && !SKIP.has(p.tagName)) translateText(root);
      return;
    }
    if (root.nodeType !== 1 && root.nodeType !== 11) return;
    if (root.nodeType === 1) {
      if (SKIP.has(root.tagName) || root.hasAttribute("data-noi18n") || root.isContentEditable) return;
      translateAttrs(root);
      // a sentence with bold / links / code inside: translated as one piece (word order differs between languages)
      if (hasMixedInline(root) && root.dataset.i18nHtml !== root.innerHTML) {
        const html = norm(root.innerHTML);
        const out = active ? find(html) : null;
        if (out != null) {
          root.innerHTML = out;
          root.dataset.i18nHtml = root.innerHTML;
          return;
        }
        if (COLLECT && !/data-|style=|class="(?!sub|muted)|href="(?!#|https?:)/.test(html)) collect(html, "html");
      }
      if (root.tagName === "INPUT" && /^(button|submit|reset)$/i.test(root.type) && root.value) {
        const out = active ? lookup(root.value) : null;
        if (out != null) root.value = out;
      }
    }
    for (let n = root.firstChild; n; n = n.nextSibling) walk(n);
  }
  window.i18nWalk = walk;

  let queue = new Set(), scheduled = false;
  function flush() {
    scheduled = false;
    const nodes = queue;
    queue = new Set();
    for (const n of nodes) if (n.isConnected) walk(n);
  }
  function start() {
    document.documentElement.lang = I.lang;
    if (active || COLLECT) {
      walk(document.body);
      if (document.title) document.title = tr(document.title);
      new MutationObserver((muts) => {
        for (const m of muts) {
          if (m.type === "childList") m.addedNodes.forEach((n) => queue.add(n));
          else if (m.type === "characterData") queue.add(m.target);
          else if (m.type === "attributes") queue.add(m.target);
        }
        if (!scheduled && queue.size) { scheduled = true; queueMicrotask(flush); }
      }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    }
  }
  if (active) {                                   // messages in pop-up boxes too
    const wrap = (name) => { const f = window[name]; if (f) window[name] = (msg, ...rest) => f.call(window, tr(msg), ...rest); };
    wrap("alert"); wrap("confirm"); wrap("prompt");
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);

  // ---------------------------------------------------------------------------------------------- choosing
  window.setLanguage = (code) => {
    document.cookie = `bumperline_lang=${encodeURIComponent(code || "")}; path=/; max-age=${code ? 31536000 : 0}; samesite=lax`;
    location.reload();
  };
  // <select> for the language: "Automatic (the browser's)" + every language, each in its own name
  window.languageMenu = (id = "langpick", cls = "") => {
    const auto = I.choice === "" || I.choice == null;
    return `<select id="${id}" class="${cls}" aria-label="Language" data-noi18n>
      <option value="" ${auto ? "selected" : ""}>🌐 ${tr("Automatic")} (${I.langs[I.browser] || "English"})</option>` +
      Object.entries(I.langs).map(([k, n]) => `<option value="${k}" ${!auto && I.lang === k ? "selected" : ""}>${n}</option>`).join("") +
      "</select>";
  };
  window.wireLanguageMenu = (id = "langpick") => {
    const s = document.getElementById(id);
    if (s) s.onchange = () => window.setLanguage(s.value);
  };
})();
