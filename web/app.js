/* Bumperline admin UI (no build step, no dependencies). */
// the station's branding (Appearance -> Branding); the page template fills window.BRAND in
const BRAND = Object.assign({ name: "Bumperline", short: "Bumperline", version: "" }, window.BRAND || {});
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const nm = (s) => `<span data-noi18n>${esc(s)}</span>`; // a user's name for something: never translated
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const view = $("#view");
// the shell: icons on the nav and sidebar buttons, the phone menu, emoji -> icons on every page
$$("[data-ic]").forEach((el) => el.insertAdjacentHTML("afterbegin", ic(el.dataset.ic)));
if ($("#langbox")) { $("#langbox").innerHTML = languageMenu("langpick", "langsel"); wireLanguageMenu("langpick"); }
if (window.iconWatch) iconWatch(document.body);
const menuOpen = (open) => {
  document.body.classList.toggle("menu", open);
  $("#menubtn").setAttribute("aria-expanded", open ? "true" : "false");
  if (open) { const a = $("nav a.active") || $("nav a"); if (a) a.focus(); }
};
$("#menubtn").onclick = () => menuOpen(!document.body.classList.contains("menu"));
$("#scrim").onclick = () => menuOpen(false);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("menu")) { menuOpen(false); $("#menubtn").focus(); } });
$$("nav a").forEach((a) => a.addEventListener("click", () => menuOpen(false)));
// pop-up dialogs (all made the same way: a full-screen backdrop holding a card): announce them, move focus in,
// and let Escape close the top one through its own Close / Cancel button so each dialog's own clean-up runs
const isDialog = (el) => el && el.nodeType === 1 && el.parentNode === document.body && el.querySelector(".card")
  && (el.classList.contains("modal-wrap") || /inset:\s*0/.test(el.getAttribute("style") || ""));
new MutationObserver((muts) => muts.forEach((m) => m.addedNodes.forEach((el) => {
  if (!isDialog(el)) return;
  el.classList.add("modal-wrap");
  const card = el.querySelector(".card");
  card.setAttribute("role", "dialog"); card.setAttribute("aria-modal", "true");
  const h = card.querySelector("h2, h1"); if (h) { h.id = h.id || "dlg" + Date.now(); card.setAttribute("aria-labelledby", h.id); }
  requestAnimationFrame(() => {
    if (card.contains(document.activeElement)) return;
    const f = card.querySelector("input:not([type=hidden]):not([disabled]), select, textarea, button:not([disabled]), a[href]");
    if (f) f.focus({ preventScroll: true });
  });
}))).observe(document.body, { childList: true });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const dlg = [...document.body.children].filter(isDialog).pop();
  if (!dlg) return;
  e.preventDefault(); e.stopPropagation();
  const btn = [...dlg.querySelectorAll("button")].find((b) => /^(close|cancel|done|not now|no)$/i.test(b.textContent.trim()) || /(close|cancel)$/i.test(b.id));
  if (btn) btn.click(); else dlg.remove();
}, true);
const ackDetail = {};       // setup checks: what each one said when shown (dismissing remembers that)
function drawHealth() {
  const el = $("#health");
  if (!el) return;
  if (!STATUS) { el.innerHTML = `<div class="hl"><span class="dot bad"></span><b>Can't reach the server</b></div>`; return; }
  const live = Object.keys(STATUS.sessions || {}).length;
  const enc = STATUS.encoder || {};
  const encName = { libx264: "CPU (x264)", h264_nvenc: "NVIDIA", h264_qsv: "Intel Quick Sync", h264_vaapi: "VAAPI", h264_amf: "AMD AMF",
    h264_videotoolbox: "Apple", h264_v4l2m2m: "V4L2" }[enc.using] || enc.using || "";
  const srv = STATUS.servers || [];
  el.innerHTML = (srv.length ? srv.map((x) => x.kind === "files"
    ? `<a class="hl" href="#/settings/folders" title="Videos played straight from folders"><span class="dot on"></span><b>${STATUS.folders || ""} folder${STATUS.folders === 1 ? "" : "s"}</b></a>`
    : `<div class="hl" title="Media server"><span class="dot on"></span><b>${esc(x.label)} connected</b></div>`).join("")
    : `<a class="hl" href="#/settings/folders" title="Where shows come from: folders of videos, Jellyfin, Emby or Plex. YouTube channels need none of them."><span class="dot"></span><b>No library connected</b></a>`) +
    (STATUS.problems && (STATUS.problems.fail || STATUS.problems.warn) ? `<a class="hl" href="#/help" title="Setup check: see Help"><span class="dot ${STATUS.problems.fail ? "bad" : "warn"}"></span><b>${STATUS.problems.fail
      ? `${STATUS.problems.fail} setup problem${STATUS.problems.fail > 1 ? "s" : ""}` : `${STATUS.problems.warn} thing${STATUS.problems.warn > 1 ? "s" : ""} to check`}</b></a>` : "") +
    (STATUS.ffmpeg && !STATUS.ffmpeg.version ? `<a class="hl" href="#/help"><span class="dot bad"></span><b>${STATUS.ffmpeg.install && STATUS.ffmpeg.install.running ? "Installing ffmpeg…" : "ffmpeg missing"}</b></a>` : "") + `
    <div class="hl" title="Channels streaming right now"><span class="dot ${live ? "live" : ""}"></span><b>${live ? `${live} channel${live > 1 ? "s" : ""} streaming` : "Nothing streaming"}</b></div>
    ${encName ? `<div class="hl" title="Video encoder${enc.problem ? ": " + esc(enc.problem) : ""}"><span class="dot ${enc.problem ? "warn" : "on"}"></span><b>${esc(encName)}</b></div>` : ""}
    ${STATUS.update && STATUS.update.available ? `<a class="hl upnote" href="#/settings/updates">${ic("download")}<b>Version ${esc(STATUS.update.latest)} is ready</b></a>` : ""}`;
}

function unlockTok() {
  try { const u = JSON.parse(localStorage.getItem("jfb-unlock") || "null"); return u && u.until * 1000 > Date.now() ? u.token : ""; } catch { return ""; }
}
function askLockCode(message) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.style.cssText = "position:fixed;inset:0;background:#000a;display:grid;place-items:center;z-index:60";
    wrap.innerHTML = `<form class="card" style="width:min(360px,92vw)"><h2>🔒 Channel lock is on</h2>
      <p class="sub">${esc(message || "Enter the lock code to make changes.")}</p>
      <input type="password" inputmode="numeric" autocomplete="off" placeholder="Lock code" style="width:100%;font-size:20px;letter-spacing:.3em">
      <p class="sub" id="lk-err" style="color:var(--red);min-height:18px"></p>
      <div class="row"><span class="spacer"></span><button type="button" class="btn" id="lk-cancel">Cancel</button><button class="btn primary">Unlock</button></div></form>`;
    document.body.appendChild(wrap);
    const input = $("input", wrap); input.focus();
    $("#lk-cancel", wrap).onclick = () => { wrap.remove(); resolve(false); };
    $("form", wrap).onsubmit = async (e) => {
      e.preventDefault();
      const r = await fetch("/api/lock/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: input.value }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { $("#lk-err", wrap).textContent = d.error || "Wrong code"; input.value = ""; input.focus(); return; }
      try { localStorage.setItem("jfb-unlock", JSON.stringify({ token: d.token, until: d.until })); } catch { }
      wrap.remove(); resolve(true);
    };
  });
}
async function api(method, path, body, raw, retried) {
  const opt = { method, headers: {} };
  if (unlockTok()) opt.headers["X-Unlock"] = unlockTok();
  if (raw) { opt.body = raw; opt.headers["Content-Type"] = raw.type || "application/octet-stream"; }
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch("/api/" + path, opt);
  const txt = await r.text();
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  if (r.status === 403 && data && data.locked && !retried && method !== "GET") {
    if (await askLockCode(data.error)) return api(method, path, body, raw, true);
  }
  if (!r.ok) throw new Error((data && data.error) || txt || r.statusText);
  return data;
}
function fmtLen(sec) {
  sec = Math.round(sec || 0);
  return sec >= 60 ? `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}` : `${sec}s`;
}
function toast(msg, err) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), err ? 7000 : 3000);
}
// ---- channels being re-planned on the server (after Save / Rebuild): a pill bottom-left while it runs, a toast
// when it's done. Keeps going if you move to another page.
const REPLANS = new Map();      // channel id -> {name, onDone: [fn], polls}
function trackReplan(cid, name, onDone) {
  const job = REPLANS.get(cid) || { name, onDone: [], polls: 0 };
  if (onDone) job.onDone.push(onDone);
  job.name = name; job.polls = 0;
  const fresh = !REPLANS.has(cid);
  REPLANS.set(cid, job);
  drawReplans();
  if (fresh) setTimeout(() => pollReplan(cid), 700);
}
async function pollReplan(cid) {
  const job = REPLANS.get(cid);
  if (!job) return;
  let busy = true;
  try { busy = (await api("GET", `channels/${cid}/status`)).rebuilding; } catch { busy = ++job.polls < 5; }
  if (busy && job.polls++ < 400) { setTimeout(() => pollReplan(cid), 1500); return; }
  REPLANS.delete(cid); drawReplans();
  toast(`✓ “${job.name}”: the schedule is up to date`);
  job.onDone.forEach((f) => { try { f(); } catch { /* the page moved on */ } });
}
function drawReplans() {
  let el = document.getElementById("replans");
  if (!REPLANS.size) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "replans"; el.className = "replans"; document.body.appendChild(el); }
  const names = [...REPLANS.values()].map((j) => j.name);
  el.innerHTML = `<span class="spin"></span> Updating ${names.length > 1 ? `${names.length} channels' schedules` : `“${esc(names[0])}” schedule`} in the background…`;
  el.title = "You can keep working or leave this page; it carries on on the server.";
}
const LOC = (window.I18N && I18N.locale) || undefined;      // dates and times in the page's language
const fmtTime = (t) => new Date(t * 1000).toLocaleTimeString(LOC, { hour: "numeric", minute: "2-digit" });
const fmtDay = (t) => new Date(t * 1000).toLocaleDateString(LOC, { weekday: "short", month: "short", day: "numeric" });
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied"); }
  catch { prompt("Copy this:", text); }
}

const SOURCE_TYPES = [["library", "Library"], ["genre", "Genre"], ["collection", "Collection"], ["series", "Series"],
  ["playlist", "Playlist"], ["tag", "Tag"], ["studio", "Studio / Network"], ["youtube", "▶ YouTube link"]];
const ORDERS = {
  shuffle: "Shuffle — everything plays once before anything repeats",
  series_rotation: "Rotate shows — random show each slot, episodes in order (classic reruns)",
  sequential: "In order — by series/season/episode or release date, then loop",
  random: "Pure random — anything can play next",
};
const LANGS = [["", "Default track"], ["eng", "English"], ["jpn", "Japanese"], ["spa", "Spanish"], ["fre", "French"],
  ["ger", "German"], ["ita", "Italian"], ["por", "Portuguese"], ["kor", "Korean"], ["chi", "Chinese"], ["rus", "Russian"], ["hin", "Hindi"]];

// ---------------------------------------------------------------- themes & fonts
let THEMES = null;
async function loadThemes(force) {
  if (!THEMES || force) THEMES = await api("GET", "themes");
  return THEMES;
}
const themeName = (id) => (THEMES?.themes.find((t) => t.id === id) || {}).name || id;
const fontInfo = (id) => (THEMES?.fonts || []).find((f) => f.id === id) || { name: id, css: "inherit" };
const fontCss = (id) => fontInfo(id).css;
// a <select> of fonts. themeFont = the font "theme" stands for (shown in the first option)
function fontOptions(value, themeFont, { clock = false, themeLabel = "Theme default", noSystem = false } = {}) {
  const fonts = (THEMES?.fonts || []).filter((f) => (clock || f.kind !== "clock") && !(noSystem && f.id === "system"));
  const group = (label, list) => list.length ? `<optgroup label="${label}">${list.map((f) =>
    `<option value="${esc(f.id)}" ${value === f.id ? "selected" : ""}>${esc(f.name)}</option>`).join("")}</optgroup>` : "";
  return (themeFont !== undefined ? `<option value="theme" ${!value || value === "theme" ? "selected" : ""}>${themeLabel} (${esc(fontInfo(themeFont).name)})</option>` : "")
    + group("Clock faces", fonts.filter((f) => f.kind === "clock"))
    + group("Display", fonts.filter((f) => f.kind === "display"))
    + group("Text", fonts.filter((f) => f.kind === "text"))
    + group("Your fonts", fonts.filter((f) => f.custom));
}
function resolveFont(value, themeFont) { return !value || value === "theme" ? themeFont : value; }
function sampleFont(el, fontId, text) {
  if (!el) return;
  el.style.fontFamily = fontCss(fontId);
  if (text !== undefined) el.textContent = text;
  const f = fontInfo(fontId); el.title = f.desc || "";
}
function clockSample(fmt) {
  const d = new Date(); let h = d.getHours(); const m = String(d.getMinutes()).padStart(2, "0"), sec = String(d.getSeconds()).padStart(2, "0");
  if (fmt === "24h") return `${String(h).padStart(2, "0")}:${m}`;
  if (fmt === "24h_sec") return `${String(h).padStart(2, "0")}:${m}:${sec}`;
  const ap = h >= 12 ? "PM" : "AM"; h = h % 12 || 12;
  if (fmt === "12h_plain") return `${h}:${m}`;
  if (fmt === "12h_sec") return `${h}:${m}:${sec} ${ap}`;
  return `${h}:${m} ${ap}`;
}
const CLOCK_PRESETS = {
  classic: { label: "Classic", font: "theme", outline: "none", shadow: true, bg_opacity: 35, opacity: 100, color: "#ffffff", format: "12h" },
  japan: { label: "🇯🇵 Japanese broadcast", font: "maru", outline: "thick", shadow: true, bg_opacity: 0, opacity: 100, color: "#ffffff", format: "12h_plain", size_percent: 5.5 },
  vcr: { label: "📼 VCR", font: "dseg7", outline: "none", shadow: false, bg_opacity: 70, opacity: 92, color: "#5cffb0", format: "24h" },
  news: { label: "📰 News ticker", font: "bebas", outline: "none", shadow: false, bg_opacity: 85, opacity: 100, color: "#ffffff", format: "12h" },
  teletext: { label: "📟 Teletext", font: "vt323", outline: "none", shadow: false, bg_opacity: 100, opacity: 100, color: "#ffff00", format: "24h_sec" },
  neon: { label: "💜 Neon", font: "audiowide", outline: "thin", shadow: true, bg_opacity: 0, opacity: 100, color: "#ff4fa3", format: "12h" },
  ghost: { label: "👻 Subtle", font: "inter", outline: "thin", shadow: false, bg_opacity: 0, opacity: 55, color: "#ffffff", format: "12h_plain" },
};

let STATUS = null;
// The admin page is one long-lived page: after the server is updated, an open tab would keep running the old page
// (while the header already shows the new version). Notice that and load the new page.
let PAGE_VERSION = null;
function checkPageVersion(v) {
  if (!v) return;
  if (!PAGE_VERSION) { PAGE_VERSION = v; return; }
  if (v === PAGE_VERSION) return;
  if (!leaveGuard || leaveGuard(true)) { location.reload(); return; }
  if ($("#newver")) return;
  const el = document.createElement("div");
  el.id = "newver"; el.className = "replans"; el.style.bottom = "64px";
  el.innerHTML = `The server was updated to v${esc(v)}. <a href="#" id="newver_go"><b>Reload this page</b></a> after saving to get the new version.`;
  document.body.appendChild(el);
  $("#newver_go").onclick = (e) => { e.preventDefault(); location.reload(); };
}
async function loadStatus() {
  try { STATUS = await api("GET", "status"); } catch (e) { STATUS = null; }
  if (STATUS) { $("#ver").textContent = "Version " + STATUS.version; checkPageVersion(STATUS.version); }
  if (STATUS && STATUS.brand) { Object.assign(BRAND, STATUS.brand); $("#station").textContent = BRAND.name; $("#mtitle").textContent = BRAND.short || BRAND.name; }
  drawHealth();
  return STATUS;
}

// --------------------------------------------------------------------------- router
const routes = { channels: showChannels, channel: showChannel, guide: showGuide, settings: showSettings, connect: showConnect, appearance: showAppearance, theme: showThemeBuilder,
  bumpers: showBumpers, bumper: showBumper, ai: showAi, profiles: showProfiles, help: showHelp };
let timer = null, leaveGuard = null, prevHash = location.hash, skipRoute = false;
async function route() {
  if (skipRoute) { skipRoute = false; return; }
  if (leaveGuard && location.hash !== prevHash && !leaveGuard()) { skipRoute = true; location.hash = prevHash; return; }
  leaveGuard = null; prevHash = location.hash;
  clearInterval(timer);
  const [name, arg] = location.hash.replace(/^#\//, "").split("/");
  const fn = routes[name] || showChannels;
  const navName = name === "channel" ? "channels" : name === "bumper" || name === "ai" ? "bumpers" : name === "theme" ? "appearance" : name || "channels";
  $$("nav a").forEach((a) => { a.classList.toggle("active", a.dataset.nav === navName); a.toggleAttribute("aria-current", a.dataset.nav === navName); });
  view.innerHTML = '<p class="muted"><span class="spin"></span> Loading…</p>';
  view.style.animation = "none"; void view.offsetWidth; view.style.animation = "";
  advPage = navName === "channels" && name === "channel" ? "channel" : name || "channels";
  try { await fn(arg); } catch (e) { view.innerHTML = `<div class="card"><h2>Something went wrong</h2><p>${esc(e.message)}</p></div>`; }
  advSetup(arg);
}

// --------------------------------------------------------------------------- simple view / Advanced options
// Each page starts with the options most people need. Anything marked class="adv" (a field, a heading with its
// fields, a whole card) waits behind the page's "Advanced options" switch, which each page remembers on this
// browser. A card with hidden options says how many and opens them in one click. Nothing is lost by hiding: the
// fields stay in the page and are saved as they are.
let advPage = "channels";
const advKey = (page) => "jfb-adv-" + page;
const advIsOn = (page = advPage) => { try { return localStorage.getItem(advKey(page)) === "1"; } catch { return false; } };
function advSet(on, page = advPage) {
  try { on ? localStorage.setItem(advKey(page), "1") : localStorage.removeItem(advKey(page)); } catch { }
  document.body.classList.toggle("adv-on", on);
  const t = $("#advtoggle");
  if (t) t.setAttribute("aria-checked", String(on));
}
const advHidden = (el) => !document.body.classList.contains("adv-on") && !!el.closest(".adv");
// Would el show if Advanced options were on? (Not when the page hides it for another reason: an editor tab that isn't
// open, music options while it isn't a music channel...)
function advWouldShow(el, root) {
  for (let e = el; e && e !== root.parentElement; e = e.parentElement) {
    if (e.hidden || e.style.display === "none" || (e.type === "file") || (e.type === "hidden")) return false;
    if (!e.classList.contains("adv") && e !== el && getComputedStyle(e).display === "none") return false;
  }
  return true;
}
const advCount = (root) => [...root.querySelectorAll(".adv")].filter((a) => !a.parentElement.closest(".adv") && advWouldShow(a, root))
  .reduce((n, a) => n + (a.dataset.advn ? +a.dataset.advn : a.matches("input, select, textarea") ? 1
    : [...a.querySelectorAll("input:not([type=hidden]):not([type=file]), select, textarea")].filter((x) => advWouldShow(x, a)).length), 0);
function advSetup(arg) {
  document.body.classList.toggle("adv-on", advIsOn());
  if (!view.querySelector(".adv")) return;
  // the switch, at the right of the page's title row
  const h1 = view.querySelector("h1");
  if (h1 && !$("#advtoggle")) {
    let row = h1.parentElement;
    if (!row.classList.contains("row")) {
      row = document.createElement("div"); row.className = "row pagehead";
      h1.replaceWith(row); row.append(h1);
      const sp = document.createElement("span"); sp.className = "spacer"; row.append(sp);
    }
    const t = document.createElement("button");
    t.type = "button"; t.id = "advtoggle"; t.className = "advtoggle"; t.setAttribute("role", "switch");
    t.setAttribute("aria-checked", String(advIsOn()));
    t.title = window.t ? window.t("Show every option on this page") : "Show every option on this page";
    t.innerHTML = `<span class="sw" aria-hidden="true"></span><span>${esc(window.t ? window.t("Advanced options") : "Advanced options")}</span>`;
    t.onclick = () => advSet(!advIsOn());
    const sp = row.querySelector(":scope > .spacer");
    sp ? sp.after(t) : row.append(t);
  }
  advCards();
  // a link to something hidden (Settings → Station's address, from a health check) opens the advanced view
  const target = arg && /^[a-z_]+$/.test(arg) && $("#" + arg);
  if (target && advHidden(target)) advSet(true);
}
// "Show 4 more options" at the bottom of each card that has hidden ones (cards are redrawn now and then: run again)
function advCards() {
  for (const c of view.querySelectorAll(".card")) {
    if (c.classList.contains("adv") || c.closest(".adv")) continue;
    let b = c.querySelector(":scope > .advmore");
    let n = c.querySelector(".adv") ? advCount(c) : -1;
    if (n === 0) n = -1;            // only explanations hidden: no need to say so
    if (n < 0) { if (b) b.remove(); continue; }
    if (!b) {
      b = document.createElement("button"); b.type = "button"; b.className = "advmore";
      b.onclick = () => { const top = c.getBoundingClientRect().top; advSet(true); scrollBy(0, c.getBoundingClientRect().top - top); };
      c.append(b);
    }
    const tr = window.t || ((x) => x);
    const label = n === 0 ? tr("More options") : n === 1 ? tr("1 more option") : tr("{0} more options", n);
    if (b.dataset.n !== String(n)) { b.dataset.n = String(n); b.innerHTML = `<span aria-hidden="true">+</span> ${esc(label)}`; }
  }
  const hiddenCards = [...view.querySelectorAll(".card.adv")].filter((c) => !c.parentElement.closest(".adv") && advWouldShow(c, view)).length;
  let f = view.querySelector(":scope > .advfoot");
  if (hiddenCards && !f) {
    f = document.createElement("div"); f.className = "advfoot";
    view.append(f);
  }
  if (f) {
    if (!hiddenCards) { f.remove(); return; }
    if (f.dataset.n === String(hiddenCards)) return;
    f.dataset.n = String(hiddenCards);
    const tr = window.t || ((x) => x);
    f.innerHTML = `<span>${esc(hiddenCards === 1 ? tr("1 more section is in Advanced options.") : tr("{0} more sections are in Advanced options.", hiddenCards))}</span>
      <button type="button" class="btn small">${esc(tr("Show advanced options"))}</button>`;
    f.querySelector("button").onclick = () => advSet(true);
  }
}
let advTick = 0;
new MutationObserver(() => { if (advTick) return; advTick = requestAnimationFrame(() => { advTick = 0; if (view.querySelector(".adv")) advCards(); }); })
  .observe(view, { childList: true, subtree: true, attributes: true, attributeFilter: ["style", "hidden"] });
// a hidden field the browser wants filled in (or that's wrong) can't be left out of sight
document.addEventListener("invalid", (e) => { if (e.target.closest && advHidden(e.target)) advSet(true); }, true);
window.addEventListener("hashchange", route);
window.addEventListener("hashchange", () => loadStatus());                  // also notices a server update
setInterval(() => { if (!document.hidden) loadStatus(); }, 120000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) loadStatus(); });
window.addEventListener("beforeunload", (e) => { if (leaveGuard && !leaveGuard(true)) { e.preventDefault(); e.returnValue = ""; } });

// --------------------------------------------------------------------------- channels list
let chanFilter = sessionStorage.getItem("jfb-cf") || "all", chanSearch = "";
const CHAN_FILTERS = [["all", "All"], ["watching", "Watching"], ["music", "Music"], ["kids", "Kids"], ["off", "Off the air"]];
const chanMatch = (f, c) => f === "all" || (f === "watching" && c.session && c.session.viewers > 0) || (f === "music" && (c.music || {}).enabled)
  || (f === "kids" && c.kids) || (f === "off" && !c.enabled);
async function showChannels() {
  const st = await loadStatus();
  if (st && !st.configured && !(await api("GET", "channels").catch(() => [])).length) {
    view.innerHTML = `<div class="card empty welcome"><img class="brandart" src="/brand/wordmark.png?v=${BRAND.version}" alt="${esc(BRAND.name)}" style="width:min(460px,80%);margin:0 auto 18px;display:block">
      <h1>Welcome to ${esc(BRAND.name)}</h1>
      <p>Where should your channels' shows come from? Pick one to start; you can mix them later.</p>
      ${ffmpegStrip(st)}
      <div class="startgrid">
        <a class="startopt" href="#/settings/folders"><b>📁 Folders of videos</b><span>Video files on this computer, a network share or a web server. No media server needed.</span></a>
        <a class="startopt" id="start_yt" href="#/channels" role="button"><b>▶ YouTube</b><span>Channels and playlists from YouTube. Nothing to set up.</span></a>
        <a class="startopt" href="#/settings/servers"><b>🖥 Jellyfin, Emby or Plex</b><span>The libraries of a media server you already have.</span></a>
        <a class="startopt" id="start_px" href="#/channels" role="button"><b>🖼 Pictures</b><span>A slideshow of your photos, with music. Just point it at a folder.</span></a>
      </div></div>`;
    $("#start_yt").onclick = async (e) => {
      e.preventDefault();
      const ch = await api("POST", "channels", { name: "New Channel" });
      location.hash = "#/channel/" + ch.id;
    };
    $("#start_px").onclick = async (e) => {
      e.preventDefault();
      const ch = await api("POST", "channels", { name: "Pictures", type: "pictures" });
      location.hash = "#/channel/" + ch.id;
    };
    return;
  }
  let chans = [];
  const drawGrid = () => {
    const q = chanSearch.trim().toLowerCase();
    const shown = chans.filter((c) => chanMatch(chanFilter, c) && (!q || `${c.number} ${c.name} ${c.group || ""} ${c.now ? c.now.title : ""}`.toLowerCase().includes(q)));
    // only the cards that changed are redrawn (every 15 s the list is fetched again; redrawing all of them made
    // scrolling stutter on big line-ups), and the progress bars are moved without redrawing anything
    const grid = $("#cgrid"), html = shown.map(card);
    const ids = shown.map((c) => c.id).join(","), same = grid.dataset.ids === ids;
    if (!shown.length) grid.innerHTML = `<div class="noresults">No channels match${q ? ` “${esc(chanSearch)}”` : ""}.</div>`;
    else if (!same) grid.innerHTML = html.join("");
    else [...grid.children].forEach((el, i) => { if (el._h !== html[i]) el.outerHTML = html[i]; });
    grid.dataset.ids = shown.length ? ids : "";
    [...grid.children].forEach((el, i) => { el._h = html[i]; });
    shown.forEach((c, i) => { const bar = grid.children[i] && grid.children[i].querySelector(".progress > div"); if (bar && c.now) { const v = progressPct(c.now); bar.style.width = v + "%"; bar.parentElement.setAttribute("aria-valuenow", Math.round(v)); } });
    $$(".seg [data-cf]").forEach((b) => { b.classList.toggle("on", b.dataset.cf === chanFilter); b.setAttribute("aria-pressed", b.dataset.cf === chanFilter ? "true" : "false"); });
    $$("[data-copy]").forEach((b) => (b.onclick = () => copy(b.dataset.copy)));
    $$("[data-cast]").forEach((b) => (b.onclick = () => castDialog(b.dataset.cast, b.dataset.name)));
    $$("[data-viewers]").forEach((b) => (b.onclick = () => viewersDialog(b.dataset.viewers, b.dataset.name)));
  };
  const drawStats = () => {
    const on = chans.filter((c) => c.enabled).length;
    const viewers = chans.reduce((n, c) => n + (c.session ? c.session.viewers || 0 : 0), 0);
    const watching = chans.filter((c) => c.session && c.session.viewers > 0).length;
    const slow = chans.filter((c) => c.session && c.session.speed && c.session.speed < 0.95).length;
    const broken = chans.filter((c) => c.enabled && !["guide", "weather", "pictures"].includes(c.type) && !c.now).length;
    $("#cstats").innerHTML = `
      <div class="stat">${ic("tv")}<div><div class="v">${on} <span class="sub">of ${chans.length}</span></div><div class="l">On the air</div></div></div>
      <div class="stat ${viewers ? "live" : ""}">${ic("eye")}<div><div class="v">${viewers}</div><div class="l">${viewers === 1 ? "Viewer" : "Viewers"} now${watching ? ` · ${watching} channel${watching > 1 ? "s" : ""}` : ""}</div></div></div>
      <div class="stat ${slow || broken ? "warn" : ""}">${ic(slow || broken ? "warn" : "ok")}<div><div class="v">${slow || broken ? slow + broken : "All good"}</div>
        <div class="l">${slow ? `${slow} encoding slowly` : broken ? `${broken} with nothing scheduled` : "Every channel is healthy"}</div></div></div>`;
    $$(".seg [data-cf]").forEach((b) => { const n = chans.filter((c) => chanMatch(b.dataset.cf, c)).length; $(".n", b).textContent = n; });
  };
  const render = async () => {
    chans = await api("GET", "channels");
    if (!$("#cgrid")) {
      view.innerHTML = `<div class="pagehead"><h1>Channels</h1>
        <input type="file" id="imp_file" accept=".json,application/json" style="display:none">
        <button class="btn" id="imp" title="Add a channel someone shared with you">${ic("upload")} Import</button>
        <button class="btn" id="newpx" title="A slideshow of photos from folders, with music">🖼 Pictures channel</button>
        <button class="btn primary" id="new">${ic("plus")} New channel</button></div>
        <div class="stats" id="cstats"></div>
        <div class="filterbar"><label class="search">${ic("search")}<input type="search" id="csearch" placeholder="Find a channel or show" aria-label="Find a channel or show" value="${esc(chanSearch)}"></label>
          <div class="seg" role="group" aria-label="Show">${CHAN_FILTERS.map(([k, l]) => `<button data-cf="${k}">${l} <span class="n"></span></button>`).join("")}</div></div>
        <div class="grid" id="cgrid"></div>`;
      $("#imp").onclick = () => $("#imp_file").click();
      $("#imp_file").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) importDialog(f); };
      $("#new").onclick = async () => {
        const ch = await api("POST", "channels", { name: "New Channel" });
        location.hash = "#/channel/" + ch.id;
      };
      $("#newpx").onclick = async () => {
        const ch = await api("POST", "channels", { name: "Pictures", type: "pictures" });
        location.hash = "#/channel/" + ch.id;
      };
      $("#csearch").oninput = (e) => { chanSearch = e.target.value; drawGrid(); };
      $$(".seg [data-cf]").forEach((b) => (b.onclick = () => { chanFilter = b.dataset.cf; sessionStorage.setItem("jfb-cf", chanFilter); drawGrid(); }));
    }
    drawStats(); drawGrid();
  };
  await render();
  timer = setInterval(() => { if (!document.hidden && !$("input:focus")) render(); }, 15000);
}

const progressPct = (now) => Math.min(100, Math.max(0, ((Date.now() / 1000 - now.start) / (now.end - now.start)) * 100)).toFixed(1);
function card(c) {
  const now = c.now, nx = c.next;
  const live = c.session && c.session.viewers > 0;
  let body;
  if (c.type === "guide") body = `<div class="now">Program guide</div><div class="sub">Scrolls through what's on every channel${c.music_path ? ", with music" : ""}.</div>`;
  else if (c.type === "pictures") body = `<div class="now">🖼 ${esc(c.now && c.now.subtitle ? c.now.subtitle : "Pictures")}</div><div class="sub">A slideshow of your pictures${c.music_path ? ", with music" : ""}.</div>`;
  else if (c.type === "weather") body = `<div class="now">🌤 ${esc(c.now ? c.now.subtitle : "Local weather")}</div><div class="sub">Forecast, radar and alerts${c.music_path ? ", with music" : ""}.</div>`;
  else if (now) body = `<div><div class="now">${nm(now.title)}</div><div class="sub">${nm(now.subtitle || "")}</div></div>
      <div class="progress" role="progressbar" aria-label="How far into this show" aria-valuemin="0" aria-valuemax="100"><div></div></div>
      <div class="times"><span>${fmtTime(now.start)}</span><span>${fmtTime(now.end)}</span></div>
      ${nx ? `<div class="nextup">Next: <b>${nm(nx.title)}</b> at ${fmtTime(nx.start)}</div>` : ""}`;
  else body = `<div class="sub">${esc(c.error || "Nothing scheduled yet. Add shows under Edit → Scheduling.")}</div>`;
  const pool = c.pool ? `<span class="sub">${c.pool.fillers ? `${c.pool.items} items · ${c.pool.hours} h · ${c.pool.fillers} fillers` : `${c.pool.items} items · ${c.pool.hours} h`}</span>` : "";
  const label = esc(c.number + " " + c.name);
  return `<article class="card chan${c.enabled ? "" : " off"}">
    <div class="head"><img class="logo" src="${c.logo_url}&s=160" alt="" width="64" height="48" decoding="async" loading="lazy">
      <div style="flex:1;min-width:0"><div class="num">CH ${esc(c.number)}</div><div class="name" title="${esc(c.name)}">${nm(c.name)}</div>
      <div class="tags">${c.type === "guide" ? '<span class="badge">Guide</span>' : c.type === "weather" ? '<span class="badge">Weather</span>' : c.type === "pictures" ? '<span class="badge">Pictures</span>' : ""}
      ${c.kids ? '<span class="badge" style="color:var(--green);border-color:color-mix(in srgb,var(--green) 60%,transparent)">🧸 Kids</span>' : c.locked ? '<span class="badge">🔒 Locked</span>' : ""}
      ${(c.music || {}).enabled ? '<span class="badge">🎵 Music</span>' : ""}
      ${(c.video || {}).resolution && c.video.resolution !== c.video.station ? `<span class="badge" data-noi18n title="${esc(RES_NAMES[c.video.resolution] || c.video.resolution)}">${esc((RES_NAMES[c.video.resolution] || c.video.resolution).split(" (")[0])}</span>` : ""}${(c.video || {}).codec === "hevc" ? '<span class="badge" data-noi18n>HEVC</span>' : ""}${(c.crt || {}).style ? '<span class="badge" data-noi18n>CRT</span>' : ""}
      ${c.enabled ? "" : '<span class="badge off">Off the air</span>'}${live ? `<button class="badge live" data-viewers="${c.id}" data-name="${label}" title="Who's watching?"><span class="dot live" style="width:7px;height:7px;box-shadow:none"></span> ${c.session.viewers} watching</button>` : ""}${pool}</div></div></div>
    <div class="body">
    ${c.session && c.session.speed && c.session.speed < 0.95 ? `<div class="sub" style="color:var(--red)">⚠ Encoding at only ${c.session.speed}× real time, so viewers will buffer. Try a faster preset, 720p, or a GPU encoder in Settings.</div>` : ""}
    ${c.session && c.session.recovered ? `<div class="sub" style="color:var(--amber)" title="${esc(c.session.recovered.why)}">↻ Stalled and restarted itself ${c.session.recovered.ago < 90 ? "just now" : Math.round(c.session.recovered.ago / 60) + " min ago"}${c.session.recovered.count > 1 ? ` (${c.session.recovered.count}× this hour)` : ""}: ${esc(c.session.recovered.why)}</div>` : ""}
    ${body}
    ${c.pool && c.pool.error ? `<div class="sub" style="color:var(--red)">${esc(c.pool.error)}</div>` : ""}</div>
    <div class="acts"><a class="btn small" href="#/channel/${c.id}" aria-label="Edit ${label}">${ic("edit")} Edit</a>
      <a class="btn small" href="/tv#${encodeURIComponent(c.number)}" target="_blank" aria-label="Watch ${label}">${ic("play")} Watch</a>
      <button class="btn small" data-cast="${c.id}" data-name="${label}" aria-label="Cast ${label}">${ic("cast")} Cast</button>
      <button class="btn small" data-copy="${esc(c.stream_url)}" title="Copy this channel's stream address" aria-label="Copy the stream address of ${label}">${ic("copy")} URL</button></div>
  </article>`;
}

// --------------------------------------------------------------------------- who's watching
const fmtSince = (sec) => sec < 90 ? `${sec} s` : sec < 5400 ? `${Math.round(sec / 60)} min` : `${(sec / 3600).toFixed(1)} h`;
async function viewersDialog(channelId, label) {
  const wrap = document.createElement("div");
  wrap.style.cssText = "position:fixed;inset:0;background:#000a;display:grid;place-items:center;z-index:50";
  wrap.innerHTML = `<div class="card" style="width:min(620px,94vw)"><h2>Who's watching ${esc(label)}</h2>
    <div id="vw-list" class="stack" style="gap:10px"><p class="sub">Loading…</p></div>
    <p class="sub" style="margin-top:12px">Each connection to the channel's stream. <b>Jellyfin</b> means someone is watching in a Jellyfin app
      (Jellyfin pulls the stream for them). Chromecasts share one feed. A device that stops reading is let go by itself after 45 seconds;
      <b>Disconnect</b> drops one now (a real player just reconnects).</p>
    <div class="row" style="margin-top:8px"><span class="spacer"></span><button class="btn" id="vw-close">Close</button></div></div>`;
  document.body.appendChild(wrap);
  let timer;
  const close = () => { clearInterval(timer); wrap.remove(); };
  wrap.onclick = (e) => { if (e.target === wrap) close(); };
  $("#vw-close", wrap).onclick = close;
  const draw = async () => {
    let list;
    try { list = await api("GET", `channels/${channelId}/viewers`); } catch (e) { $("#vw-list", wrap).innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
    $("#vw-list", wrap).innerHTML = list.length ? list.map((v) => `<div class="row" style="align-items:flex-start;gap:10px">
      <div style="flex:1;min-width:0"><b>${esc(v.label || "Unknown")}</b>
        <div class="sub">${v.ip ? esc(v.ip) : ""}${v.host ? ` · ${esc(v.host)}` : ""} · watching for ${fmtSince(v.seconds)}${v.bytes ? ` · ${(v.bytes / 1e6).toFixed(0)} MB sent` : ""}
          ${v.idle > 15 && v.kind !== "hls" ? ` · <span style="color:var(--red)">not receiving for ${v.idle} s</span>` : ""}</div>
        ${v.ua && v.kind !== "hls" ? `<div class="sub" style="opacity:.7;word-break:break-all">${esc(v.ua)}</div>` : ""}</div>
      <button class="btn small" data-kick="${esc(v.id)}">Disconnect</button></div>`).join("")
      : '<p class="sub">Nobody is connected right now. (The channel keeps running for a few seconds after the last viewer leaves.)</p>';
    $$("[data-kick]", wrap).forEach((b) => (b.onclick = async () => {
      try { await api("POST", `channels/${channelId}/viewers/${b.dataset.kick}/kick`); toast("Disconnected"); draw(); }
      catch (e) { toast(e.message, true); }
    }));
  };
  draw();
  timer = setInterval(() => { if (document.body.contains(wrap)) draw(); else clearInterval(timer); }, 5000);
}

// --------------------------------------------------------------------------- casting
async function castDialog(channelId, label) {
  const wrap = document.createElement("div");
  wrap.style.cssText = "position:fixed;inset:0;background:#000a;display:grid;place-items:center;z-index:50";
  wrap.innerHTML = `<div class="card" style="width:min(460px,92vw)"><h2>Cast ${esc(label)}</h2>
    <p class="sub" id="cd-hint">Looking for Chromecasts…</p><div id="cd-list" class="stack" style="gap:8px"></div>
    <div class="row" style="margin-top:14px"><span class="spacer"></span><button class="btn" id="cd-close">Close</button></div></div>`;
  document.body.appendChild(wrap);
  const close = () => wrap.remove();
  wrap.onclick = (e) => { if (e.target === wrap) close(); };
  $("#cd-close", wrap).onclick = close;
  let d;
  try { d = await api("GET", "cast/devices"); } catch (e) { $("#cd-hint", wrap).textContent = e.message; return; }
  if (!d.available) { $("#cd-hint", wrap).textContent = d.error; return; }
  $("#cd-hint", wrap).innerHTML = d.devices.length ? `Streams from <code>${esc(d.base_url)}</code>` :
    "No Chromecasts found yet. Check that the TV is on and on the same network, or add its IP under Settings → Chromecast.";
  $("#cd-list", wrap).innerHTML = d.devices.map((x) => `<div class="row"><b style="flex:1">📺 ${esc(x.name)} <span class="sub">${esc(x.model)}</span></b>
      ${x.channel ? `<button class="btn small" data-stop="${esc(x.id)}">Stop</button>` : ""}
      <button class="btn small primary" data-play="${esc(x.id)}">Cast here</button></div>`).join("");
  $$("[data-play]", wrap).forEach((b) => (b.onclick = async () => {
    b.disabled = true; b.textContent = "Starting…";
    try { await api("POST", "cast/play", { device: b.dataset.play, channel: channelId }); toast("Casting — the TV should start in a few seconds"); close(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = "Cast here"; }
  }));
  $$("[data-stop]", wrap).forEach((b) => (b.onclick = async () => { await api("POST", "cast/stop", { device: b.dataset.stop }); toast("Stopped"); close(); }));
}

// --------------------------------------------------------------------------- channel editor
function cornerPicker(id, value) {
  return `<div class="corners" data-corner="${id}">${["top-left", "top-right", "bottom-left", "bottom-right"]
    .map((p) => `<button type="button" title="${p}" data-pos="${p}" class="${p === value ? "on" : ""}"></button>`).join("")}</div>`;
}
function sourcePicker(id, title, help, cls = "") {
  return `<div class="wide${cls}" data-advn="1"><h3>${title}</h3>${help ? `<p class="sub" style="margin-top:-4px">${help}</p>` : ""}
    <div class="chips" id="${id}-chips"></div>
    <div class="searchbox" style="margin-top:8px">
      <select id="${id}-srv" class="srvpick" aria-label="Media server" style="display:none"></select>
      <select id="${id}-type">${SOURCE_TYPES.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
      <input type="text" id="${id}-q" placeholder="Filter…" style="width:140px">
      <select id="${id}-list" class="big"><option value="">Choose…</option></select>
      <input type="url" id="${id}-yt" class="big" placeholder="Paste a YouTube video, playlist or channel link" style="display:none">
      <button type="button" class="btn small" id="${id}-add">Add</button>
    </div>
    <div class="row ytopts" id="${id}-ytopts" style="display:none">
      <label class="f">Videos to take <span class="sub">(0 = all)</span><input type="number" id="${id}-ytn" min="0" step="50" value="500"></label>
      <label class="f">Skip shorter than <span class="sub">(minutes)</span><input type="number" id="${id}-ytmin" min="0" step="1" placeholder="no limit"></label>
      <label class="f">Skip longer than <span class="sub">(minutes)</span><input type="number" id="${id}-ytmax" min="0" step="1" placeholder="no limit"></label>
    </div>
    <div class="sub" id="${id}-ytnote" style="display:none;margin-top:4px"></div></div>`;
}
const SERVER_LABEL = { jellyfin: "Jellyfin", emby: "Emby", plex: "Plex", files: "Folders" };
// what a source can be, by where it comes from (folders have no collections, playlists, tags or studios)
const FILE_TYPES = [["library", "Whole folder"], ["folder", "Subfolder"], ["series", "Show"], ["genre", "Genre (from .nfo files)"]];
const typesFor = (server) => server ? (server === "files" ? FILE_TYPES : SOURCE_TYPES.filter(([v]) => v !== "youtube")).concat([["youtube", "▶ YouTube link"]])
  : [["youtube", "▶ YouTube link"]];
const typeName = (s) => (s.server === "files" ? { library: "folder", folder: "subfolder", series: "show" }[s.type] : "") || s.type;
// a source's server label on its chip, when more than one server is connected (or it's from one that isn't any more)
const srvTag = (s) => {
  const k = s.server || "jellyfin", conn = (STATUS?.servers || []).map((x) => x.kind);
  return conn.length > 1 || !conn.includes(k) ? `${SERVER_LABEL[k] || k} · ` : "";
};
function wireSourcePicker(id, list, onChange = () => { }) {
  const chips = $(`#${id}-chips`), type = $(`#${id}-type`), q = $(`#${id}-q`), sel = $(`#${id}-list`), srv = $(`#${id}-srv`);
  const servers = (STATUS?.servers || []).map((x) => x.kind);
  srv.innerHTML = servers.map((k) => `<option value="${k}">${SERVER_LABEL[k]}</option>`).join("");
  const setTypes = () => {           // the kinds of source the chosen server has (keeping the choice if it can)
    const was = type.value, opts = typesFor(servers.length ? srv.value : "");
    type.innerHTML = opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    type.value = opts.some(([v]) => v === was) ? was : opts[0][0];
  };
  setTypes();
  const srvMode = () => { srv.style.display = servers.length > 1 && type.value !== "youtube" ? "" : "none"; };
  const yt = $(`#${id}-yt`), ytnote = $(`#${id}-ytnote`), ytopts = $(`#${id}-ytopts`);
  const ytn = $(`#${id}-ytn`), ytmin = $(`#${id}-ytmin`), ytmax = $(`#${id}-ytmax`);
  let ytEdit = -1;           // index of the YouTube source being changed (clicked chip), or -1 when adding
  const ytMeta = (s) => {
    const bits = [];
    if (!/watch\?|youtu\.be\//.test(s.id)) bits.push(+s.limit === 0 ? "all videos" : `${/list=/.test(s.id) ? "first" : "newest"} ${s.limit ?? 500}`);
    if (+s.min_minutes || +s.max_minutes) bits.push(+s.min_minutes && +s.max_minutes ? `${s.min_minutes}–${s.max_minutes} min` : +s.min_minutes ? `≥ ${s.min_minutes} min` : `≤ ${s.max_minutes} min`);
    return bits.length ? ` <span class="sub">· ${bits.join(" · ")}</span>` : "";
  };
  const draw = () => {
    chips.innerHTML = list.length ? list.map((s, i) => s.type === "youtube"
      ? `<span class="chip yt ${ytEdit === i ? "editing" : ""}" title="${esc(s.id)} (click to change)" data-yt="${i}"><b>▶ YouTube</b>${esc(s.name)}${ytMeta(s)}<button type="button" data-i="${i}">×</button></span>`
      : `<span class="chip"><b>${esc(srvTag(s))}${esc(typeName(s))}</b>${esc(s.name)}<button type="button" data-i="${i}">×</button></span>`).join("")
      : '<span class="sub">None</span>';
    $$("[data-yt]", chips).forEach((c) => (c.onclick = (e) => {
      if (e.target.closest("button")) return;
      const s = list[+c.dataset.yt];
      ytEdit = +c.dataset.yt; type.value = "youtube"; ytMode();
      yt.value = s.id; ytn.value = s.limit ?? 500; ytmin.value = s.min_minutes || ""; ytmax.value = s.max_minutes || "";
      $(`#${id}-add`).textContent = "Update"; ytnote.textContent = "Change the settings, then click Update."; draw();
    }));
    $$("button", chips).forEach((b) => (b.onclick = () => { list.splice(+b.dataset.i, 1); if (ytEdit >= 0) { ytEdit = -1; $(`#${id}-add`).textContent = "Add"; } draw(); onChange(); }));
  };
  let cache = {};
  const ytMode = () => {
    const on = type.value === "youtube";
    q.style.display = sel.style.display = on ? "none" : ""; yt.style.display = on ? "" : "none";
    ytnote.style.display = ytopts.style.display = on ? "" : "none";
    if (on && !ytnote.textContent) ytnote.textContent = "A video, a playlist or a whole channel. From a channel, the newest videos are taken; from a playlist, the first ones (0 = all of them, which can take a few minutes for a big channel). They play straight from YouTube; nothing is downloaded.";
    if (!on && ytEdit >= 0) { ytEdit = -1; $(`#${id}-add`).textContent = "Add"; draw(); }
    return on;
  };
  const load = async () => {
    srvMode();
    if (ytMode()) return;
    const key = srv.value + "|" + type.value + "|" + q.value;
    sel.innerHTML = "<option>Loading…</option>";
    try {
      cache[key] = cache[key] || (await api("GET", `media/sources?server=${srv.value}&type=${type.value}&q=${encodeURIComponent(q.value)}`));
      sel.innerHTML = `<option value="">Choose ${type.selectedOptions[0].text.toLowerCase()}… (${cache[key].length})</option>` +
        cache[key].map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
    } catch (e) { sel.innerHTML = `<option value="">${esc(e.message)}</option>`; }
  };
  type.onchange = load;
  srv.onchange = () => { setTypes(); load(); };
  let deb; q.oninput = () => { clearTimeout(deb); deb = setTimeout(load, 350); };
  const addYouTube = async () => {
    const url = yt.value.trim();
    if (!url) return;
    const btn = $(`#${id}-add`);
    const limit = Math.max(0, Math.round(+ytn.value || 0)), mn = Math.max(0, +ytmin.value || 0), mx = Math.max(0, +ytmax.value || 0);
    if (mn && mx && mn >= mx) { ytnote.textContent = "⚠ “Skip shorter than” must be less than “Skip longer than”."; return; }
    btn.disabled = true;
    ytnote.innerHTML = `<span class="spin"></span> Reading that from YouTube… ${limit === 0 || limit > 1000 ? "(every video of a big channel can take a few minutes)" : "(a big channel can take a minute)"}`;
    try {
      const r = await api("GET", `youtube/inspect?url=${encodeURIComponent(url)}&limit=${limit}&min=${mn}&max=${mx}`);
      if (!r.videos) throw new Error(r.by_length ? `All ${r.by_length} videos are outside the length limits.` : r.skipped ? "Nothing playable there (live streams, upcoming premieres and private videos are left out)." : "No videos found there.");
      const what = r.kind === "channel" ? "channel" : r.kind === "playlist" ? "playlist" : "video";
      const src = { type: "youtube", id: r.url, name: r.kind === "video" ? r.title : `${r.title} (${what}, ${r.videos} videos)`, limit };
      if (mn) src.min_minutes = mn;
      if (mx) src.max_minutes = mx;
      const at = ytEdit >= 0 ? ytEdit : list.findIndex((s) => s.type === "youtube" && s.id === r.url);
      if (at >= 0) list[at] = src; else list.push(src);
      ytnote.textContent = `✓ ${ytEdit >= 0 ? "Updated" : "Added"}: ${r.title}: ${r.videos} video${r.videos === 1 ? "" : "s"}, ${r.hours} hours` +
        (r.by_length ? `; ${r.by_length} left out for their length` : "") + (r.skipped ? `; ${r.skipped} skipped (live, upcoming, private or deleted)` : "") + ".";
      ytEdit = -1; btn.textContent = "Add";
      yt.value = ""; draw(); onChange();
    } catch (e) { ytnote.textContent = "⚠ " + e.message; }
    finally { btn.disabled = false; }
  };
  yt.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addYouTube(); } });
  $(`#${id}-add`).onclick = () => {
    if (type.value === "youtube") return addYouTube();
    if (!sel.value) return;
    const name = sel.selectedOptions[0].text;
    const server = servers.length ? srv.value : "jellyfin";
    if (!list.some((s) => s.type === type.value && s.id === sel.value && (s.server || "jellyfin") === server)) {
      const src = { type: type.value, id: sel.value, name };
      if (server !== "jellyfin") src.server = server;          // Jellyfin sources stay as they always were
      list.push(src);
    }
    draw(); onChange();
  };
  draw(); load();
}

// What an untouched setting is, so the simple view only hides options nobody has changed.
let DEFS = null;
const loadDefs = async () => DEFS || (DEFS = await api("GET", "defaults").catch(() => ({ settings: {}, channel: {} })));
// " adv" (hidden until Advanced options) when every named setting of obj is still at its default: whatever has been
// changed stays in view. With no keys it's simply " adv".
function advAt(obj, def, keys) {
  for (const k of keys || []) {
    const v = obj ? obj[k] : undefined;
    if (v === undefined || v === null) continue;
    const d = def ? def[k] : undefined;
    if (d === undefined ? v !== "" && v !== false && v !== 0 && !(Array.isArray(v) && !v.length) && !(typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length)
      : JSON.stringify(v) !== JSON.stringify(d)) return "";
  }
  return " adv";
}
async function showChannel(id) {
  const [ch, TH] = await Promise.all([api("GET", "channels/" + id), loadThemes(), STATUS ? null : loadStatus(), loadDefs()]);   // status: which media servers
  const CD = DEFS.channel || {}, A = (obj, def, ...keys) => advAt(obj, def, keys);
  const stationTheme = TH.current || "classic";
  const chTheme = () => TH.themes.find((t) => t.id === ($("#theme")?.value || stationTheme)) || TH.themes[0];
  const weather = ch.type === "weather";
  const guide = ch.type === "guide" || weather;      // channels drawn live instead of playing a schedule
  const pictures = ch.type === "pictures";           // a slideshow of pictures from folders
  const drawn = guide || pictures;                   // no schedule, commercials or bumpers
  const PXC = ch.pictures || {}, pxPaths = [...(PXC.paths || [])];
  let pxRefresh = null;
  const PX_TRANS = [["fade", "Crossfade"], ["fadeblack", "Fade through black"], ["fadewhite", "Fade through white"], ["dissolve", "Dissolve"],
    ["slide", "Slide"], ["smooth", "Soft wipe"], ["wipe", "Wipe"], ["circle", "Circle"], ["radial", "Clock wipe"], ["zoom", "Zoom in"],
    ["blur", "Blur"], ["pixelize", "Pixelate"], ["squeeze", "Squeeze"], ["gray", "Through grey"], ["random", "A different one each time"], ["cut", "None (cut)"]];
  const WX = ch.weather || {}, WXL = WX.location || {};
  const WX_SLIDES = [["current", "Current conditions"], ["hourly", "Next 12 hours"], ["daily", "7-day forecast"], ["radar_local", "Local radar"],
    ["radar_regional", "Regional radar"], ["radar_future", "Future radar (forecast, US only)"], ["almanac", "Sun & moon"], ["alerts", "Weather alerts (only when there are any)"]];
  const sources = [...(ch.sources || [])], exclude = [...(ch.exclude || [])], fillers = [...(ch.filler_sources || [])];
  const slots = (ch.slots || []).map((s) => ({ ...s, sources: [...(s.sources || [])], days: [...(s.days || [])] }));
  const blocks = JSON.parse(JSON.stringify(ch.blocks || []));      // programming blocks (advanced, optional)
  const logo = ch.logo || {}, clock = ch.clock || {}, un = ch.up_next || {}, hl = ch.header_logo || {}, mu = ch.music || {}, pg = mu.progress || {};
  const sel = (id, label, opts, val, cls = "", bare = false) => {
    const s = `<select id="${id}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${String(val) === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
    return bare ? s : `<label class="f ${cls}">${label}${s}</label>`;
  };
  const HL_MODES = [["station", `Station logo (${esc(BRAND.short)})`], ["channel", "This channel's logo"], ["custom", "A different image…"],
    ["name", "Station name as text"], ["none", "Nothing"]];
  const br = ch.breaks || {}, bu = ch.bumpers || {}, sub = ch.subtitles || {}, rc = ch.recap || {};
  const stationRes = (ch.video || {}).station || "1280x720";
  const crt = ch.crt || {};
  const brSources = [...(br.sources || [])], buSources = [...(bu.sources || [])];
  view.innerHTML = `
  <div class="row" style="margin-bottom:16px"><a href="#/channels" class="btn small">← Channels</a>
    <h1 style="margin:0">${esc(ch.number)} · ${nm(ch.name)}</h1><span class="spacer"></span>
    <a class="btn" href="/tv#${encodeURIComponent(ch.number)}" target="_blank">▶ Watch</a>
    <button class="btn" id="castbtn">Cast…</button>
    <span class="sub" id="unsaved" style="display:none;color:var(--accent)">Unsaved changes</span>
    <button class="btn primary" id="save">Save</button></div>
  <div class="tabs" id="chtabs" role="tablist">${(pictures ? [["content", "🖼 Pictures"], ["appearance", "🎨 Appearance"]]
    : guide ? [["appearance", "🎨 Appearance"], ["content", weather ? "🌤 Weather" : "📺 Guide"]]
    : [["appearance", "🎨 Appearance"], ["scheduling", "📅 Scheduling"], ["commercials", "📢 Commercials"], ["bumpers", "✨ Bumpers"]])
    .map(([k, l]) => `<button class="tab" role="tab" data-tab="${k}">${l}</button>`).join("")}</div>
  <div class="editor">
   <div class="stack">
    <div class="card" data-tab="appearance"><h2>Channel</h2><div class="form">
      <label class="f">Name<input type="text" id="name" value="${esc(ch.name)}"></label>
      <label class="f">Number<input type="number" id="number" step="0.1" value="${esc(ch.number)}"></label>
      <label class="f${A(ch, CD, "group")}">Group (shown in Jellyfin)<input type="text" id="group" value="${esc(ch.group || "")}" placeholder="e.g. Kids"></label>
      <label class="f">Type<select id="type"><option value="standard">Regular channel</option><option value="guide" ${ch.type === "guide" ? "selected" : ""}>Guide channel</option><option value="weather" ${weather ? "selected" : ""}>Weather channel</option><option value="pictures" ${pictures ? "selected" : ""}>Pictures channel</option></select></label>
      <label class="check"><input type="checkbox" id="enabled" ${ch.enabled ? "checked" : ""}> On the air</label>
      <label class="check wide"><input type="checkbox" id="kids" ${ch.kids ? "checked" : ""}> 🧸 Kids channel: always watchable, even when the channel lock is on</label>
      ${guide ? "" : `<label class="f wide${A(ch, CD, "screen_off_minutes")}">🌙 Sleep channel: turn the screen off by itself (picture goes black, sound keeps playing)
        <select id="screen_off">${[[0, "Never"], [1, "After 1 minute"], [2, "After 2 minutes"], [5, "After 5 minutes"], [10, "After 10 minutes"], [15, "After 15 minutes"], [30, "After 30 minutes"]]
          .map(([v, l]) => `<option value="${v}" ${(+ch.screen_off_minutes || 0) === v ? "selected" : ""}>${l}</option>`).join("")}</select>
        <span class="sub">Counts from when you tune in or last press a button, on the TV page and the TV app. Any button brings the picture back.</span></label>`}
      ${guide ? "" : `<label class="f${A(ch, CD, "guide_listing", "guide_block_title", "guide_block_minutes")}">📋 In the guide<select id="guide_listing">${GUIDE_LISTING.map(([v, l]) => `<option value="${v}" ${(ch.guide_listing || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f gl_blk${A(ch, CD, "guide_listing", "guide_block_title", "guide_block_minutes")}">Block title<input type="text" id="guide_block_title" value="${esc(ch.guide_block_title || "")}" placeholder="${(ch.music || {}).enabled ? "Music Videos" : esc(ch.name)}"></label>
      <label class="f gl_blk${A(ch, CD, "guide_listing", "guide_block_title", "guide_block_minutes")}">Block length<select id="guide_block_minutes">${[[30, "Half an hour"], [60, "An hour"], [120, "Two hours"]].map(([v, l]) => `<option value="${v}" ${(+ch.guide_block_minutes || 30) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <p class="sub wide gl_note${A(ch, CD, "guide_listing", "guide_block_title", "guide_block_minutes")}" style="margin:0"></p>`}
      <label class="f wide${guide ? "" : A(ch, CD, "theme")}">Theme ${weather ? "(the whole weather channel)" : guide ? "(the whole guide channel)" : "(Up Next / standby cards, Up Next banner, default clock font)"}
        <select id="theme"><option value="">Station theme (${esc(themeName(stationTheme))})</option>
        ${TH.themes.filter((t) => !t.hidden || ch.theme === t.id).map((t) => `<option value="${t.id}" ${ch.theme === t.id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select></label>
    </div>
    <div class="row" style="margin-top:14px;gap:8px"><button class="btn small" id="restart">Restart stream</button>
      <a class="btn small" href="/api/channels/${ch.id}/log" target="_blank">Log</a>
      ${drawn ? "" : `<button class="btn small" id="export_ch" title="Save this channel to a file you can share">⬇ Export channel</button>`}<span class="spacer"></span>
      <button class="btn small danger" id="delete">Delete channel</button></div></div>
    <div class="card" data-tab="appearance" id="piccard"><h2>Picture quality</h2>
      <p class="sub" style="margin-top:0">How big a picture this channel sends. A bigger picture takes more work to make and more of the network to send, so keep 4K for the channels that have 4K shows.</p>
      <div class="form">
        <label class="f">Resolution<select id="ch_res">${[["", (window.t ? window.t("Same as the station ({0})") : "Same as the station ({0})").replace("{0}", (RES_NAMES[stationRes] || stationRes).split(" (")[0])], ["auto", "Auto: whatever suits this channel's shows"],
          ["1280x720", RES_NAMES["1280x720"]], ["1920x1080", RES_NAMES["1920x1080"]], ["2560x1440", RES_NAMES["2560x1440"]], ["3840x2160", RES_NAMES["3840x2160"]]]
          .map(([v, l]) => `<option value="${v}" ${(ch.resolution || "") === v ? "selected" : ""}${v === "auto" ? "" : " data-noi18n"}>${l}</option>`).join("")}</select></label>
        <label class="f">Video format<select id="ch_codec"><option value="" ${ch.video_codec === "hevc" ? "" : "selected"}>H.264 (plays everywhere)</option>
          <option value="hevc" ${ch.video_codec === "hevc" ? "selected" : ""}>HEVC / H.265 (half the data)</option></select></label>
        <label class="f${A(ch, CD, "video_bitrate_kbps")}">Video bitrate (kbps, 0 = worked out for you)<input type="number" id="ch_kbps" min="0" max="100000" step="50" value="${+ch.video_bitrate_kbps || 0}"></label>
      </div>
      <p class="sub" id="pic_now" data-noi18n></p>
      <p class="sub" id="pic_auto" style="display:none">Auto looks at a sample of this channel's shows and picks the smallest standard size that holds most of them, up to the limit in <a href="#/settings/auto_resolution_max">Settings → Video</a>. It decides when the stream starts and keeps that size while it runs.</p>
      <div class="warnbox" id="pic_hevc" style="display:none;margin-top:10px">HEVC needs a player that can show it. The TV app and most browsers can when the device has an HEVC decoder (nearly every 4K TV and recent phone or computer does); Firefox and older Chromecasts often can't. A viewer whose device can't play it is told so instead of seeing a black screen. HDR is still converted to standard colours.</div>
      <div class="warnbox" id="pic_big" style="display:none;margin-top:10px">A 4K picture is about nine times the work of 720p. A graphics card encoder (Settings → Video) is strongly recommended; if the channel can't keep up, viewers will buffer and the channel's log will say so.</div>
    </div>
    <div class="card" data-tab="appearance" id="crtcard"><h2>📺 CRT effect</h2>
      <p class="sub" style="margin-top:0">Make this channel look like it's on an old television: scanlines, soft edges, the glow of a tube. It covers everything on the channel (shows, cards, the logo and clock) and every player shows it.</p>
      <div class="form">
        <label class="f">Look<select id="crt_style">${CRT_STYLES.map(([v, l]) => `<option value="${v}" ${crt.style === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f crt_on">Strength<select id="crt_strength">${[["subtle", "Subtle"], ["normal", "Normal"], ["strong", "Strong"]].map(([v, l]) => `<option value="${v}" ${(crt.strength || "normal") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f crt_on">Screen shape<select id="crt_shape">${[["flat", "Square corners"], ["rounded", "Rounded corners"], ["curved", "Curved tube"]].map(([v, l]) => `<option value="${v}" ${(crt.shape || "rounded") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      </div>
      <p class="sub crt_on" id="crt_note"></p>
      <div class="preview crt_on" id="crt_pv" style="margin-top:10px;max-width:720px"><img alt="" data-nodirty></div>
      <p class="sub crt_on">The preview is a test picture, not what's on now. Saving restarts the channel's stream. The effect is extra work for the computer (see the note above), and fine lines need more data to stay crisp: if the picture turns blocky, raise this channel's bitrate under Picture quality.</p>
    </div>
    ${pictures ? `<div class="card" data-tab="content"><h2>🖼 Pictures</h2>
      <p class="sub" style="margin-top:0">A slideshow of photos from folders on the computer ${esc(BRAND.short || BRAND.name)} runs on, with music if you like.
        Phone photos are turned the right way up; HEIC, RAW and videos are left out.</p>
      <h3>Where the pictures are</h3>
      <div id="px_paths" class="chips" style="margin-bottom:8px"></div>
      <div class="row" style="gap:6px;flex-wrap:nowrap"><input type="text" id="px_add_path" style="flex:1" spellcheck="false" placeholder="A folder or a single picture, e.g. /photos/2024 or D:\\Pictures" data-nodirty>
        <button class="btn small" type="button" id="px_add">Add</button><button class="btn small" type="button" id="px_browse">📁 Browse…</button></div>
      <label class="check" style="margin-top:8px"><input type="checkbox" id="px_sub" ${PXC.subfolders !== false ? "checked" : ""}> Include the folders inside them</label>
      <div class="sub" id="px_found" style="margin-top:8px"></div>
      <div id="px_thumbs" class="pxthumbs"></div>
      <h3>Slideshow</h3><div class="form">
        <label class="f">Seconds per picture<input type="number" id="px_secs" min="2" max="600" step="1" value="${PXC.seconds || 8}"></label>
        ${sel("px_order", "Order", [["shuffle", "Shuffled (each picture once a round)"], ["name", "By folder and file name"], ["oldest", "Oldest first (date taken)"],
          ["newest", "Newest first (date taken)"], ["memories", "Memories: this week in other years first"]], PXC.order || "shuffle")}
        ${sel("px_trans", "Transition", PX_TRANS, PXC.transition || "fade")}
        <label class="f${A(PXC, CD.pictures, "transition_seconds")}">Transition length: <span id="px_tlen_val">${PXC.transition_seconds ?? 1} s</span><input type="range" id="px_tlen" min="0.25" max="3" step="0.25" value="${PXC.transition_seconds ?? 1}"></label>
        ${sel("px_motion", "Movement", [["kenburns", "Slow zoom and pan (Ken Burns)"], ["none", "Still"]], PXC.motion || "kenburns", A(PXC, CD.pictures, "motion").trim())}
        ${sel("px_fit", "Framing", [["blur", "Whole picture, blurred copy behind"], ["black", "Whole picture, black bars"], ["fill", "Fill the screen (crops the edges)"]], PXC.fit || "blur", A(PXC, CD.pictures, "fit").trim())}
        ${sel("px_cap", "Caption", [["none", "None"], ["date", "Date taken"], ["folder", "Folder name"], ["folder_date", "Folder and date"], ["name", "File name"]], PXC.caption || "none", A(PXC, CD.pictures, "caption").trim())}
        ${sel("px_cap_pos", "Caption position", [["bottom-left", "Bottom left"], ["bottom-center", "Bottom centre"], ["bottom-right", "Bottom right"], ["top-left", "Top left"], ["top-right", "Top right"]], PXC.caption_position || "bottom-left", A(PXC, CD.pictures, "caption", "caption_position").trim())}
      </div>
      <h3>Music</h3><div class="form">
        <label class="f wide">A song or a folder of music on the same computer (optional)<input type="text" id="music_path" value="${esc(ch.music_path || "")}" placeholder="e.g. /music/Relaxing or D:\\Music\\Piano"></label>
        <div class="wide row" style="gap:6px"><button class="btn small" type="button" id="px_mbrowse">📁 Browse…</button>
          <span class="sub">Songs play whole, in a shuffled order, at the same loudness as your channels (music volume: on the Bumpers page). Without music the channel is silent.</span></div>
      </div>
      <p class="sub">The channel's clock and logo are on the 🎨 Appearance tab. Skip on the TV brings new pictures and the next song.</p></div>` :
    weather ? `<div class="card" data-tab="content"><h2>🌤 Weather channel</h2><div class="form">
      <label class="f">Location<select id="wx_mode">${[["auto", "Automatic (from your internet connection)"], ["zip", "ZIP / postal code"], ["city", "City name"], ["coords", "Exact coordinates"]]
        .map(([v, l]) => `<option value="${v}" ${(WXL.mode || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f wxm" data-m="zip">ZIP / postal code<input type="text" id="wx_zip" value="${esc(WXL.zip || "")}" placeholder="62701"></label>
      <label class="f wxm" data-m="zip">Country (2-letter code)<input type="text" id="wx_country" maxlength="2" value="${esc(WXL.country || "US")}"></label>
      <label class="f wxm" data-m="city">City<input type="text" id="wx_query" value="${esc(WXL.query || "")}" placeholder="Springfield, Illinois"></label>
      <label class="f wxm" data-m="coords">Latitude<input type="text" id="wx_lat" value="${esc(WXL.lat ?? "")}" placeholder="39.80"></label>
      <label class="f wxm" data-m="coords">Longitude<input type="text" id="wx_lon" value="${esc(WXL.lon ?? "")}" placeholder="-89.65"></label>
      <label class="f">Name shown on screen (optional)<input type="text" id="wx_name" value="${esc(WXL.name || "")}" placeholder="automatic"></label>
      <div class="wide row"><button class="btn small" id="wx_check">📍 Check location &amp; weather</button><span class="sub" id="wx_result">Save first if you changed the location.</span></div>
      <label class="f">Units<select id="wx_units">${[["auto", "Automatic (°F in the US)"], ["imperial", "°F, mph, inches"], ["metric", "°C, km/h, hPa"]]
        .map(([v, l]) => `<option value="${v}" ${(WX.units || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f${A(clock, CD.clock, "format")}">Clock format<select id="guide_clock_fmt">${Object.entries(TH.clock_formats).map(([k, v]) => `<option value="${k}" ${(clock.format || "12h") === k ? "selected" : ""}>${{"12h": "12-hour", "12h_plain": "12-hour, no AM/PM", "12h_sec": "12-hour with seconds", "24h": "24-hour", "24h_sec": "24-hour with seconds"}[k]} (${v})</option>`).join("")}</select></label>
      <div class="wide"><h3>Screens, in order</h3><div class="row">${WX_SLIDES.map(([k, l]) =>
        `<label class="check"><input type="checkbox" data-wxslide="${k}" ${(WX.slides || WX_SLIDES.map((x) => x[0])).includes(k) ? "checked" : ""}> ${l}</label>`).join("")}</div></div>
      <label class="f${A(WX, CD.weather, "slide_seconds")}">Seconds per screen<input type="number" id="wx_secs" min="5" max="60" value="${WX.slide_seconds || 10}"></label>
      <div class="wide zooms${A(WX, CD.weather, "radar_zoom_local", "radar_zoom_regional", "radar_zoom_future")}" data-advn="1"><h3>Radar maps: how far in or out</h3><div class="zoomgrid">
        ${[["local", "Local radar", 4, 10, 7], ["regional", "Regional radar", 3, 8, 5], ["future", "Future radar", 4, 9, 6]].map(([k, l, lo, hi, d]) =>
          `<label class="f">${l}: <b data-zv="${k}"></b><input type="range" id="wx_z_${k}" min="${lo}" max="${hi}" step="1" value="${+WX["radar_zoom_" + k] || d}">
           <span class="row sub" style="justify-content:space-between"><span>zoomed out</span><span>zoomed in</span></span></label>`).join("")}</div>
        <p class="sub" style="margin:0">Zoomed in closer than the standard local view, the street map keeps getting sharper while the radar
          picture is enlarged (radar services don't offer finer detail). After you save, the new maps are fetched straight away and show within a minute.</p></div>
      <label class="f${A(WX, CD.weather, "radar_frames")}">Radar loop length<select id="wx_frames">${[3, 6, 9, 12].map((n) => `<option value="${n}" ${(WX.radar_frames || 6) === n ? "selected" : ""}>${n * 10} minutes</option>`).join("")}</select></label>
      <label class="f${A(WX, CD.weather, "radar_min_dbz")}">Radar: hide weak echoes (US)<select id="wx_mindbz">${[["all", "Show everything (raw, incl. clear-air static)"], [5, "Below 5 dBZ"],
        [10, "Below 10 dBZ (recommended)"], [15, "Below 15 dBZ"], [20, "Below 20 dBZ (rain only)"]].map(([v, l]) =>
        `<option value="${v}" ${String(WX.radar_min_dbz ?? 10) === String(v) ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="check"><input type="checkbox" id="wx_alerts" ${WX.alerts !== false ? "checked" : ""}> Severe weather alerts (US)</label>
      <label class="check${A(WX, CD.weather, "crawl")}"><input type="checkbox" id="wx_crawl" ${WX.crawl !== false ? "checked" : ""}> Scrolling crawl along the bottom</label>
      <label class="f${A(WX, CD.weather, "crawl", "crawl_speed")}">Crawl speed<input type="range" id="wx_speed" min="40" max="250" value="${WX.crawl_speed || 110}"></label>
      <label class="f wide${A(ch, CD, "music_path")}">Background music (file or folder on the Broadcast server)<input type="text" id="music_path" value="${esc(ch.music_path || "")}" placeholder="D:\\Music\\Smooth Jazz"></label>
      <label class="f${A(ch, CD, "guide_font", "guide_display_font")}">Text font<select id="guide_font">${fontOptions(ch.guide_font, chTheme().fonts.guide)}</select></label>
      <label class="f${A(ch, CD, "guide_font", "guide_display_font")}">Big numbers &amp; headings font<select id="guide_display_font">${fontOptions(ch.guide_display_font, chTheme().fonts.guide_display)}</select></label>
      <div class="fontsample wide${A(ch, CD, "guide_font", "guide_display_font")}" id="guide_sample">72° Partly Cloudy · High 75° · Low 58°</div>
    </div><p class="sub adv">Forecasts from Open-Meteo, alerts from the US National Weather Service, radar from RainViewer, maps © OpenStreetMap contributors / CARTO.
      Free for personal use, no accounts or keys. The channel keeps showing the last good forecast if the internet drops.</p></div>` : guide ? `<div class="card" data-tab="content"><h2>Guide channel</h2><div class="form">
      <label class="f wide${A(ch, CD, "music_path")}">Background music (file or folder on the Broadcast server)<input type="text" id="music_path" value="${esc(ch.music_path || "")}" placeholder="D:\\Music\\Smooth Jazz"></label>
      <label class="f${A(ch, CD, "guide_scroll_speed")}">Scroll speed<input type="range" id="guide_scroll_speed" min="10" max="120" value="${ch.guide_scroll_speed || 40}"></label>
      <label class="f${A(clock, CD.clock, "format")}">Clock format<select id="guide_clock_fmt">${Object.entries(TH.clock_formats).map(([k, v]) => `<option value="${k}" ${(clock.format || "12h") === k ? "selected" : ""}>${{"12h": "12-hour", "12h_plain": "12-hour, no AM/PM", "12h_sec": "12-hour with seconds", "24h": "24-hour", "24h_sec": "24-hour with seconds"}[k]} (${v})</option>`).join("")}</select></label>
      <label class="f${A(ch, CD, "guide_font", "guide_display_font")}">Listings font<select id="guide_font">${fontOptions(ch.guide_font, chTheme().fonts.guide)}</select></label>
      <label class="f${A(ch, CD, "guide_font", "guide_display_font")}">Clock &amp; channel numbers font<select id="guide_display_font">${fontOptions(ch.guide_display_font, chTheme().fonts.guide_display)}</select></label>
      <div class="fontsample wide${A(ch, CD, "guide_font", "guide_display_font")}" id="guide_sample">Tokyo Night Drive · となりのアニメ</div>
    </div><p class="sub">The guide lists every regular channel that's on the air, with a spotlight on what's playing now.</p>
      <h3>What the guide lists</h3>
      <p class="sub" style="margin-top:0">How each channel appears here, on the Guide page and in Jellyfin's guide. <b>One block</b> folds short videos into
        readable half-hour blocks (“Music Videos: Madonna, Prince & 6 more”). Changes save right away.</p>
      <div id="gl_table" class="stack" style="gap:6px" data-nodirty><p class="sub">Loading…</p></div></div>` : `
    <div class="card" data-tab="scheduling"><h2>Programming</h2>
      <div class="warnbox" id="reg_blk_note" style="display:none;margin-bottom:12px"></div><div class="form">
      ${sourcePicker("src", "What plays on this channel", "Mix and match libraries, folders, genres, collections, single shows, playlists, tags, studios/networks and YouTube links.")}
      ${sourcePicker("exc", "Never play", "Optional: anything matching these is removed (e.g. exclude the Horror genre from a kids channel).", A(ch, CD, "exclude"))}
      <div class="wide${A(ch, CD, "item_types", "include_specials")}" data-advn="2"><h3>Item types</h3><div class="row">${["Movie", "Episode", "MusicVideo", "Video"].map((t) =>
        `<label class="check"><input type="checkbox" data-itype="${t}" ${(ch.item_types || []).includes(t) ? "checked" : ""}> ${t === "MusicVideo" ? "Music videos" : t === "Video" ? "Home videos" : t + "s"}</label>`).join("")}
        <label class="check"><input type="checkbox" id="include_specials" ${ch.include_specials ? "checked" : ""}> Include specials (season 0)</label></div></div>
      <label class="f${A(ch, CD, "min_minutes", "max_minutes")}">Shortest item (minutes, 0 = any)<input type="number" id="min_minutes" min="0" value="${ch.min_minutes || 0}"></label>
      <label class="f${A(ch, CD, "min_minutes", "max_minutes")}">Longest item (minutes, 0 = any)<input type="number" id="max_minutes" min="0" value="${ch.max_minutes || 0}"></label>
      <label class="f wide">Order<select id="order">${Object.entries(ORDERS).map(([k, v]) => `<option value="${k}" ${ch.order === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="check wide${A(ch, CD, "no_repeat_show")}"><input type="checkbox" id="no_repeat_show" ${ch.no_repeat_show !== false ? "checked" : ""}> Never play the same show twice in a row
        <span class="sub">(another show always airs in between, when the channel has more than one)</span></label>
      <label class="f">Start times<select id="padding_minutes">${[[0, "Back-to-back"], [15, "On the quarter hour"], [30, "On the half hour (:00 / :30)"], [60, "On the hour"]]
        .map(([v, l]) => `<option value="${v}" ${+ch.padding_minutes === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f${A(ch, CD, "audio_language")}">Audio language<select id="audio_language">${LANGS.map(([v, l]) => `<option value="${v}" ${ch.audio_language === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="check${A(ch, CD, "normalize_audio")}"><input type="checkbox" id="normalize_audio" ${ch.normalize_audio ? "checked" : ""}> Even out loudness</label>
      ${sourcePicker("fil", "Filler for the gaps", "When shows start on the hour/half hour, gaps are filled with these (commercials, music videos, shorts ≤ 15 min). Anything left over shows an “Up Next” card.", A(ch, CD, "filler_sources"))}
      <label class="f wide${A(ch, CD, "music_path")}">Music under “Up Next” cards (file or folder on the Broadcast server, optional)<input type="text" id="music_path" value="${esc(ch.music_path || "")}"></label>
    </div></div>
    <div class="card${(ch.slots || []).some((x) => x.kind !== "marathon") ? "" : " adv"}" data-tab="scheduling" id="slotcard"><h2>📅 Time slots</h2>
      <p class="sub" style="margin-top:0">Shows, movies or collections that air at set times, like “The Simpsons, Mon–Fri 8–9 PM” or
        “a movie every Friday at 8”. Regular programming fills the rest of the day. Changes apply when you save.</p>
      <div id="slotlist"></div>
      <div id="sloted" class="slotedit" style="display:none"></div>
      <div class="row" style="margin-top:8px"><button class="btn" id="slot_add">+ Add a time slot</button></div></div>
    <div class="card${(ch.slots || []).some((x) => x.kind === "marathon") ? "" : " adv"}" data-tab="scheduling" id="maracard"><h2>🏃 Marathons</h2>
      <p class="sub" style="margin-top:0">One show back to back, for 1 to 24 hours. Schedule one up to 7 days ahead. While it's on it takes over
        the channel, including any time slots. Changes apply when you save.</p>
      <div id="maralist"></div>
      <div id="maraed" class="slotedit" style="display:none"></div>
      <div class="row" style="margin-top:8px"><button class="btn" id="mara_add">+ Schedule a marathon</button></div></div>
    <div class="card${A(ch, CD, "blocks", "regular_block")}" data-tab="scheduling" id="blockcard"><details id="blk_adv" ${blocks.length || ch.regular_block ? "open" : ""}>
      <summary><h2 style="display:inline">🧩 Programming blocks</h2> <span class="badge">Advanced</span></summary>
      <p class="sub">Optional. A block is a sequence that repeats, like “1 episode of one show, a promo, 2 cartoons”, with each show
        keeping its own place. Use one as the regular programming, or have a time slot play it. Without blocks, the channel schedules
        exactly as set above. Blocks can also be written as a YAML file (import / export below), to recreate a whole broadcast day or keep
        it under version control.</p>
      <div class="form"><label class="f wide">Regular programming<select id="regular_block"></select></label></div>
      <div id="blklist" style="margin-top:8px"></div>
      <div id="blked" class="slotedit" style="display:none"></div>
      <div class="row" style="margin-top:8px;flex-wrap:wrap"><button class="btn" id="blk_add">+ New block</button>
        <span class="spacer"></span><button class="btn" id="blk_import">⬆ Import YAML…</button><button class="btn" id="blk_export">⬇ Export YAML</button></div>
    </details></div>
    ${guide ? "" : `<div class="card" data-tab="appearance"><h2>🎵 Music channel</h2>
      <label class="check"><input type="checkbox" id="mu_on" ${mu.enabled ? "checked" : ""}> This is a music channel: show what's playing (song, artist, length)</label>
      <div class="form" id="mu_opts" style="margin-top:12px">
        <label class="f">Show<select id="mu_style">${[["both", "Corner credits and a ticker"], ["corner", "Corner credits (like music video channels)"], ["ticker", "A Now Playing ticker"]]
          .map(([v, l]) => `<option value="${v}" ${(mu.style || "both") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f mu_c${A(mu, CD.music, "corner_position", "corner_when", "corner_details", "ticker_position", "show_next")}">Corner<select id="mu_cpos">${[["bottom-left", "Bottom left"], ["bottom-right", "Bottom right"], ["top-left", "Top left"], ["top-right", "Top right"]]
          .map(([v, l]) => `<option value="${v}" ${(mu.corner_position || "bottom-left") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f mu_c${A(mu, CD.music, "corner_position", "corner_when", "corner_details", "ticker_position", "show_next")}">Corner credits show<select id="mu_when"><option value="start_end">At the start and near the end of each video</option>
          <option value="always" ${mu.corner_when === "always" ? "selected" : ""}>The whole time</option></select></label>
        <label class="check mu_c${A(mu, CD.music, "corner_position", "corner_when", "corner_details", "ticker_position", "show_next")}"><input type="checkbox" id="mu_details" ${mu.corner_details !== false ? "checked" : ""}> Include album, year and record label</label>
        <label class="f mu_t${A(mu, CD.music, "corner_position", "corner_when", "corner_details", "ticker_position", "show_next")}">Ticker<select id="mu_tpos"><option value="bottom">Along the bottom</option><option value="top" ${mu.ticker_position === "top" ? "selected" : ""}>Along the top</option></select></label>
        <label class="check mu_t${A(mu, CD.music, "corner_position", "corner_when", "corner_details", "ticker_position", "show_next")}"><input type="checkbox" id="mu_next" ${mu.show_next !== false ? "checked" : ""}> Ticker also says what's up next</label>
        <label class="check wide"><input type="checkbox" id="mu_viz" ${mu.visualizer !== false ? "checked" : ""}> Viewers can switch to a visualizer
          (Winamp / Media Player style, on the TV page and the TV app)</label>
      </div>
      <div class="${A(pg, (CD.music || {}).progress, ...Object.keys((CD.music || {}).progress || {})).trim()}"><h3>⏱ Song progress</h3>
      <label class="check"><input type="checkbox" id="pg_on" ${pg.enabled !== false ? "checked" : ""}> Show how far into the song it is</label>
      <div class="form" id="pg_opts" style="margin-top:10px">
        ${sel("pg_style", "Show", [["bar_time", "A bar with the times"], ["bar", "Just the bar"], ["time", "Just the time"]], pg.style || "bar_time")}
        ${sel("pg_fmt", "Times", [["elapsed_total", "1:23 / 3:45 (gone and length)"], ["elapsed_remaining", "1:23 and -2:22 (gone and left)"],
          ["remaining", "-2:22 (time left)"], ["elapsed", "1:23 (time gone)"]], pg.time_format || "elapsed_total", "pg_t")}
        ${sel("pg_place", "Where", [["bottom", "Along the bottom"], ["top", "Along the top"], ["corner", "In a corner"],
          ["credits", "Under the corner credits"]], pg.place || "bottom")}
        ${sel("pg_corner", "Corner", [["bottom-right", "Bottom right"], ["bottom-left", "Bottom left"], ["top-right", "Top right"], ["top-left", "Top left"]],
          pg.corner || "bottom-right", "pg_c")}
        ${sel("pg_width", "Length", [["small", "Short"], ["medium", "Medium"], ["large", "Long"]], pg.width || "medium", "pg_w")}
        ${sel("pg_thick", "Thickness", [["thin", "Thin"], ["medium", "Medium"], ["thick", "Thick"]], pg.thickness || "medium", "pg_b")}
        <label class="f pg_b">Colour<span class="row" style="gap:8px">${sel("pg_colsel", "", [["", "The theme's colour"], ["#ffffff", "White"], ["#ff3b30", "Red"],
          ["#22c55e", "Green"], ["#3b82f6", "Blue"], ["#ff2e88", "Pink"], ["#ffd23f", "Gold"], ["custom", "Your own…"]],
          ["", "#ffffff", "#ff3b30", "#22c55e", "#3b82f6", "#ff2e88", "#ffd23f"].includes(pg.color || "") ? (pg.color || "") : "custom", "", true)}
          <input type="color" id="pg_color" value="${esc(pg.color || "#ffd23f")}" style="width:48px;height:34px;padding:2px"></span></label>
        ${sel("pg_text", "Text size", [["small", "Small"], ["medium", "Medium"], ["large", "Large"]], pg.text_size || "medium", "pg_t")}
        ${sel("pg_when", "When", [["always", "The whole time"], ["credits", "With the corner credits"], ["start_end", "First 15 s and last 30 s"],
          ["end", "Last 30 seconds"]], pg.when || "always")}
      </div>
      <p class="sub">Drawn into the picture like the ticker, so every TV and app shows it; the visualizer shows its own bar too. The logo, clock and
        credits make room for it.</p></div>
      <p class="sub adv">Song details come from Jellyfin (artist, album, year and studio/label on music videos) or, for YouTube videos, from YouTube's
        music info or the video title (“Artist - Song”). Only shows and videos get them, not commercials or bumpers. With the ticker on, the
        logo and clock move clear of it. Click <b>Preview</b> above to see it.</p></div>`}
    <div class="card" data-tab="appearance"><h2>Subtitles</h2>
      <div class="form">
        <label class="f wide">Show subtitles<select id="sub_mode">${[["off", "Off"], ["always", "Always, when the show has them"],
          ["foreign", "Only when the audio isn't in my language (e.g. Japanese audio → English subtitles)"],
          ["forced", "Only “forced” subtitles (signs, songs and foreign-language lines)"]].map(([v, l]) =>
          `<option value="${v}" ${(sub.mode || "off") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f">Subtitle language<select id="sub_lang">${LANGS.filter(([v]) => v).map(([v, l]) => `<option value="${v}" ${(sub.language || "eng") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}">Size<select id="sub_size">${["small", "medium", "large", "huge"].map((x) => `<option ${(sub.size || "medium") === x ? "selected" : ""}>${x}</option>`).join("")}</select></label>
        <label class="f${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}">Font (plain-text subtitles)<select id="sub_font"><option value="">Standard</option>${fontOptions(sub.font || "", undefined, { noSystem: true })}</select></label>
        <label class="f${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}">Look<select id="sub_style"><option value="outline">White with black outline</option><option value="box" ${sub.style === "box" ? "selected" : ""}>On a dark box</option></select></label>
        <label class="f${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}" id="sub_outline_l">Outline<select id="sub_outline">${[["thin", "Thin"], ["medium", "Medium"], ["thick", "Thick"]].map(([v, l]) =>
          `<option value="${v}" ${(sub.outline || "medium") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f wide${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}">YouTube videos<select id="sub_yt">${[["manual", "Only subtitles made by the uploader"],
          ["auto", "Also YouTube's auto-generated captions (when there are no others)"],
          ["translate", "Also auto-translated captions (when the video has none in my language)"]].map(([v, l]) =>
          `<option value="${v}" ${(sub.youtube || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="check wide${A(sub, CD.subtitles, "size", "font", "style", "outline", "youtube", "programs_only")}"><input type="checkbox" id="sub_prog" ${sub.programs_only !== false ? "checked" : ""}> Shows and movies only (no subtitles on commercials and filler)</label>
        <label class="check wide${A(sub, CD.subtitles, "prefetch")}"><input type="checkbox" id="sub_pre" ${sub.prefetch !== false ? "checked" : ""}> Get subtitles ready before shows start, even when nobody's watching (recommended: subtitles inside big video files take the media server minutes to pull out the first time)</label>
      </div>
      <div class="row adv" style="margin-top:10px"><button class="btn small" id="sub_check">🔍 Check subtitles on what's on now</button>
        <span class="sub">Save first if you changed anything.</span></div>
      <div id="sub_result" class="sub" style="margin-top:8px"></div>
      <p class="sub adv">Subtitles are drawn into the picture, so they show on every TV, browser and Chromecast. Text subtitles (SRT, ASS) and
        Blu-ray/DVD picture subtitles both work. Picture subtitles follow the size and outline above too: Medium is the disc's own size,
        and Thin and Medium trim the outline drawn on the disc (Thick leaves it as it is). Styled anime (ASS) subtitles keep their own fonts (the ones that come with the video) and colours;
        their dialogue follows the size above, while signs, titles and song lyrics stay as they were typeset. Japanese, Chinese and Korean
        subtitles automatically use a font that has those characters.</p></div>
    <div class="card" data-tab="commercials"><h2>Commercial breaks</h2>
      <label class="check"><input type="checkbox" id="br_on" ${br.enabled ? "checked" : ""}> Interrupt shows with commercial breaks, then pick up right where they left off</label>
      <div class="form" style="margin-top:12px">
        ${sourcePicker("brk", "Commercials come from", "Make a library in Jellyfin (e.g. “Commercials”, Home Videos type) full of short clips and pick it here.")}
        <label class="f">Minutes of show between breaks<input type="number" id="br_interval" min="1" step="0.5" value="${br.interval_minutes ?? 8}"></label>
        <label class="f">Break length (seconds)<input type="number" id="br_len" min="5" step="5" value="${br.length_seconds ?? 120}"></label>
        <label class="f${A(br, CD.breaks, "min_tail_minutes", "max_per_program", "episodes", "movies", "use_chapters", "show_graphics")}">No breaks in the last … minutes<input type="number" id="br_tail" min="0" step="0.5" value="${br.min_tail_minutes ?? 3}"></label>
        <label class="f${A(br, CD.breaks, "min_tail_minutes", "max_per_program", "episodes", "movies", "use_chapters", "show_graphics")}">Max breaks per show (0 = no limit)<input type="number" id="br_max" min="0" value="${br.max_per_program || 0}"></label>
        <div class="wide row${A(br, CD.breaks, "min_tail_minutes", "max_per_program", "episodes", "movies", "use_chapters", "show_graphics")}">
          <label class="check"><input type="checkbox" id="br_eps" ${br.episodes !== false ? "checked" : ""}> During episodes</label>
          <label class="check"><input type="checkbox" id="br_movies" ${br.movies !== false ? "checked" : ""}> During movies</label>
          <label class="check"><input type="checkbox" id="br_ch" ${br.use_chapters !== false ? "checked" : ""}> Snap to chapter marks (act breaks) when the file has them</label>
          <label class="check"><input type="checkbox" id="br_gfx" ${br.show_graphics ? "checked" : ""}> Keep logo &amp; clock on commercials</label></div>
        <label class="check wide${A(br, CD.breaks, "split", "split_over_seconds")}"><input type="checkbox" id="br_split" ${br.split !== false ? "checked" : ""}> Find the separate ads inside long commercial videos (compilations)</label>
        <label class="f${A(br, CD.breaks, "split", "split_over_seconds")}">…in videos longer than (seconds)<input type="number" id="br_split_over" min="20" step="10" value="${br.split_over_seconds ?? 90}"></label>
        <div class="wide" id="br_comp"></div>
      </div>
      <p class="sub">Breaks are filled with whole commercials up to the length you set. The guide still lists each show as one block, like real TV.</p></div>
    <div class="card" data-tab="bumpers"><h2>Bumpers</h2>
      <label class="check"><input type="checkbox" id="bu_on" ${bu.enabled ? "checked" : ""}> Play bumpers</label>
      <div class="row" style="margin-top:10px">
        <label class="check"><input type="checkbox" id="bu_into" ${bu.into_break !== false ? "checked" : ""}> Going into a break</label>
        <label class="check"><input type="checkbox" id="bu_out" ${bu.out_of_break !== false ? "checked" : ""}> Coming back from a break</label>
        <label class="check"><input type="checkbox" id="bu_between" ${bu.between_programs !== false ? "checked" : ""}> Between shows (“next: …”)</label>
        <label class="check${A(bu, CD.bumpers, "show_graphics")}"><input type="checkbox" id="bu_gfx" ${bu.show_graphics ? "checked" : ""}> Keep logo &amp; clock on bumpers</label></div>
      <div class="form" style="margin-top:10px"><label class="f${A(bu, CD.bumpers, "every_breaks")}">Bumpers around commercial breaks<select id="bu_every">${[[1, "Every break"], [2, "Every 2nd break"], [3, "Every 3rd break"], [4, "Every 4th break"]].map(([v, l]) => `<option value="${v}" ${(bu.every_breaks || 1) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
      <div class="${A(bu, CD.bumpers, "ids").trim()}" data-advn="1"><h3>Text bumpers to use <a href="#/bumpers" style="font-size:12px;text-transform:none;letter-spacing:0">edit bumpers →</a></h3>
      <div class="row" id="bu_list" style="max-height:240px;overflow:auto"><span class="sub">Loading…</span></div>
      <p class="sub">None ticked = use all of them. “Going into a break” only applies when commercial breaks are on.</p></div>
      <div class="form">${sourcePicker("bmp", "Video bumpers from Jellyfin (optional)", "Short clips (under 5 minutes) mixed in with the text bumpers at any spot.", A(bu, CD.bumpers, "sources"))}</div></div>
    <div class="card" data-tab="bumpers" id="rc_card"><h2>Recap card</h2>
      <p class="sub" style="margin-top:0">A short card between shows: “That was … Up next … After that … Only on (this channel).” Each line arrives after the one before, in the channel's theme.</p>
      <label class="check"><input type="checkbox" id="rc_on" ${rc.enabled ? "checked" : ""}> Show a recap card between shows</label>
      <div class="form" style="margin-top:10px">
        <label class="f">How often<select id="rc_every">${[[1, "After every show"], [2, "After every 2nd show"], [3, "After every 3rd show"], [4, "After every 4th show"]].map(([v, l]) => `<option value="${v}" ${(rc.every || 1) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f">Seconds on screen<input type="number" id="rc_secs" min="5" max="30" value="${rc.seconds ?? 10}"></label></div>
      <div class="row" style="margin-top:10px"><button class="btn small" type="button" id="rc_prev">Preview</button>
        <span class="sub">Its wording and look belong to the theme: <a href="#/appearance">Appearance</a>, edit the theme, <b>Recap card</b>.</span></div>
      <div class="preview" id="rc_pv" style="display:none;margin-top:10px"><img alt=""></div>
      <p class="sub">The card takes the “between shows” bumper's place. With “every 2nd show” or less often, a bumper still plays at the other show changes if those are on.</p></div>`}
   </div>
   <div class="stack">
    ${guide ? "" : `<div class="card" data-tab="scheduling"><h2>Schedule</h2><div class="row" style="margin-bottom:10px">
      <span class="sub" id="poolinfo"></span><span class="spacer"></span>
      ${guide ? "" : `<button class="btn small" id="skip" title="Stop what's playing and move on. A show is skipped entirely; an ad or bumper just that one.">⏭ Skip what's on</button>
      <button class="btn small" id="rebuild" title="Re-read the library and reshuffle everything after what is on now">Rebuild schedule</button>
      <button class="btn small" id="rebuild_now" title="Re-read the library and start a fresh schedule right now, replacing what's on too">Rebuild including now</button>`}
</div>
      <div class="sched" id="sched"><p class="sub">${guide ? `The ${weather ? "weather" : "guide"} channel has no schedule of its own.` : "Loading…"}</p></div></div>`}
    ${guide ? "" : `<div class="card" data-tab="scheduling" id="poolcard"><h2>📊 What's on this channel</h2>
      <div class="row"><div class="seg" id="pool_mode">${[["items", "Items"], ["hours", "Hours"], ["plan", "Airtime goal"], ["sched", "Scheduled"]]
        .map(([k, l]) => `<button class="btn small" data-pm="${k}">${l}</button>`).join("")}</div><span class="spacer"></span><span class="sub" id="pool_total">Loading…</span></div>
      <div class="poolwrap"><svg id="pool_pie" viewBox="-110 -110 220 220" aria-label="Pool breakdown"></svg><div id="pool_legend"></div></div>
      <div class="${A(ch, CD, "balance").trim()}"><h3>Balance the airtime</h3>
      <p class="sub" style="margin-top:0">Off by default: every episode and movie gets its turn, so a show with 300 episodes airs far more than one with 10.
        Slide right to even things out, or give single shows more or less time with their own sliders. Saving rebuilds the schedule after what's on now.</p>
      <div class="form"><label class="f wide">Even out the shows: <b id="bal_val"></b>
        <input type="range" id="bal_strength" min="0" max="100" step="5" value="${+((ch.balance || {}).strength) || 0}">
        <span class="row sub" style="justify-content:space-between"><span>Off (as the pool is)</span><span>Equal time for every show</span></span></label></div>
      <div class="row"><button class="btn small" id="bal_reset">Reset balancing</button><span class="sub" id="bal_note"></span></div></div></div>`}
    <div class="card" data-tab="appearance"><h2>On-screen graphics</h2>
      <div class="preview" id="pv"><div class="hint">Click “Preview” to render a frame with your logo and clock.</div></div>
      <div class="row" style="margin-top:10px"><button class="btn small" id="preview">Preview</button>${weather ? `<select id="pv_slide">${WX_SLIDES.map(([k, l]) => `<option value="${k}">${l.replace(/ \(.*/, "")}</option>`).join("")}</select>` : ""}<span class="sub">${guide && !weather ? "Shows your changes before you save them." : "Save first to preview changes."}</span></div>
      ${guide ? `
      <h3>Corner logo</h3>
      <p class="sub" style="margin-top:0">What sits in the top-left corner of the ${weather ? "weather" : "guide"} screen.</p>
      <div class="form">
        <label class="f">Show<select id="hl_mode">${HL_MODES.map(([v, l]) => `<option value="${v}" ${(hl.mode || "station") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f${A(hl, CD.header_logo, "size")}">Size: <span id="hl_size_val">${hl.size || 100}%</span><input type="range" id="hl_size" min="50" max="160" step="10" value="${hl.size || 100}"></label>
        <div class="row wide" id="hl_custom">${hl.file ? `<img src="/api/channels/${ch.id}/header_logo?v=${Date.now()}" class="hlthumb" alt="">` : ""}
          <input type="file" id="hlfile" accept="image/*" style="display:none">
          <button class="btn small" id="hl_upload">${hl.file ? "Replace image…" : "Upload image…"}</button>
          ${hl.file ? '<button class="btn small" id="hl_rm">Remove</button>' : '<span class="sub">PNG with a transparent background looks best.</span>'}</div>
        <label class="check wide${A(hl, CD.header_logo, "recolor")}" id="hl_recolor_l"><input type="checkbox" id="hl_recolor" ${hl.recolor ? "checked" : ""}> Recolour it to match the theme <span class="sub">(for one-colour logos on a transparent background)</span></label>
      </div>
      ${weather ? "" : `<div class="${A(ch.guide_header, CD.guide_header, ...Object.keys(CD.guide_header || {})).trim()}">${guideLayoutHTML(ch.guide_header)}</div>`}
      <h3>Channel logo</h3>
      <p class="sub" style="margin-top:0">Shown next to this channel in the guide listings, the TV page and app, and Jellyfin's Live TV.</p>
      <div class="row"><img src="${ch.logo_url}" style="height:48px;background:#0005;border-radius:6px;padding:4px" id="logoimg">
        <input type="file" id="logofile" accept="image/*" style="display:none">
        <button class="btn small" id="upload">Upload image…</button>
        ${logo.file ? '<button class="btn small" id="rmlogo">Remove</button>' : '<span class="sub">Using a generated badge</span>'}</div>
      <p class="sub" style="margin:6px 0 0">Transparent edges are trimmed off when you upload, so the logo fills its space.</p>` : `
      <h3>Channel logo (“bug”)</h3>
      <div class="row"><img src="${ch.logo_url}" style="height:48px;background:#0005;border-radius:6px;padding:4px" id="logoimg">
        <input type="file" id="logofile" accept="image/*" style="display:none">
        <button class="btn small" id="upload">Upload image…</button>
        ${logo.file ? '<button class="btn small" id="rmlogo">Remove</button>' : '<span class="sub">No logo shown on video</span>'}</div>
      <p class="sub" style="margin:6px 0 0">Transparent edges are trimmed off when you upload, so the logo fills its space.</p>
      <div class="row" style="margin-top:12px;align-items:flex-start">
        <div><div class="sub">Corner</div>${cornerPicker("logo", logo.position || "top-right")}</div>
        <div class="stack" style="gap:8px;flex:1">
          <label class="f">Size <input type="range" id="logo_size" min="4" max="30" value="${logo.size_percent || 12}"></label>
          <label class="f${A(logo, CD.logo, "opacity")}">Opacity <input type="range" id="logo_opacity" min="10" max="100" value="${Math.round((logo.opacity ?? 0.85) * 100)}"></label></div></div>
      <h3>Clock</h3>
      <label class="check"><input type="checkbox" id="clock_on" ${clock.enabled ? "checked" : ""}> Show the time on screen</label>
      <div class="row" style="margin-top:10px;align-items:flex-start">
        <div><div class="sub">Corner</div>${cornerPicker("clock", clock.position || "top-left")}</div>
        <div class="stack" style="gap:8px;flex:1">
          <label class="f">Format<select id="clock_fmt">${Object.entries(TH.clock_formats).map(([k, v]) => `<option value="${k}" ${(clock.format || "12h") === k ? "selected" : ""}>${{"12h": "12-hour", "12h_plain": "12-hour, no AM/PM", "12h_sec": "12-hour with seconds", "24h": "24-hour", "24h_sec": "24-hour with seconds"}[k]} (${v})</option>`).join("")}</select></label>
          <label class="f">Size <input type="range" id="clock_size" min="2" max="9" step="0.5" value="${clock.size_percent || 4.5}"></label></div></div>
      <div class="sub${A(clock, CD.clock, "font", "color", "opacity", "bg_opacity", "outline", "shadow")}" style="margin-top:10px">Quick styles</div>
      <div class="presets${A(clock, CD.clock, "font", "color", "opacity", "bg_opacity", "outline", "shadow")}">${Object.entries(CLOCK_PRESETS).map(([k, p]) => `<button class="btn small" data-preset="${k}">${p.label}</button>`).join("")}</div>
      <div class="form${A(clock, CD.clock, "font", "color", "opacity", "bg_opacity", "outline", "shadow")}" style="margin-top:12px">
        <label class="f">Font<select id="clock_font">${fontOptions(clock.font, chTheme().fonts.clock, { clock: true })}</select></label>
        <label class="f">Colour<input type="color" id="clock_color" value="${esc(clock.color || "#ffffff")}"></label>
        <div class="fontsample wide" id="clock_sample" style="background:#000 linear-gradient(135deg,#2a3a5a,#556b2f);justify-content:center;font-size:34px"><span></span></div>
        <label class="f">Clock opacity: <span id="clock_op_val">${clock.opacity ?? 100}%</span>
          <input type="range" id="clock_op" min="10" max="100" step="5" value="${clock.opacity ?? 100}"></label>
        <label class="f">Bar behind the time: <span id="clock_bg_val">${clock.bg_opacity ?? 35}%</span>
          <input type="range" id="clock_bg" min="0" max="100" step="5" value="${clock.bg_opacity ?? 35}"></label>
        <label class="f">Outline<select id="clock_outline">${[["none", "None"], ["thin", "Thin"], ["thick", "Thick (Japanese TV style)"]].map(([v, l]) => `<option value="${v}" ${(clock.outline || "none") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="check"><input type="checkbox" id="clock_shadow" ${clock.shadow !== false ? "checked" : ""}> Drop shadow</label></div>
      <p class="sub adv">The clock uses the Broadcast server's time zone. The 7-segment faces only have digits: pair them with 24-hour or “no AM/PM”.</p>
      <div ${pictures ? 'style="display:none"' : ""}><h3>“Up next” banner</h3>
      <label class="check"><input type="checkbox" id="un_on" ${un.enabled ? "checked" : ""}> Show the next show's title near the end of each program</label>
      <div class="form${A(un, CD.up_next, "seconds_before_end", "duration")}" style="margin-top:10px">
        <label class="f">Seconds before the end<input type="number" id="un_before" min="10" value="${un.seconds_before_end || 90}"></label>
        <label class="f">Show for (seconds)<input type="number" id="un_dur" min="3" value="${un.duration || 12}"></label></div></div>`}
    </div>
   </div>
  </div>`;

  const glDraw = () => {          // block title / length only matter when the channel is listed in blocks
    if (!$("#guide_listing")) return;
    const v = $("#guide_listing").value, music = $("#mu_on") ? $("#mu_on").checked : false;
    const blocks = v === "block" || (v === "auto" && music);
    $$(".gl_blk").forEach((el) => (el.style.display = blocks || (pictures && v !== "hidden") ? "" : "none"));
    if (pictures) {
      $("#guide_block_minutes").closest("label").style.display = "none";
      $(".gl_note").textContent = v === "hidden" ? "Left out of the guide channel and the Guide page. Jellyfin's guide still lists it."
        : "Listed in hour-long blocks, under the block title (or the channel's name).";
      return;
    }
    $(".gl_note").textContent = v === "hidden" ? "Left out of the guide channel and the Guide page. Jellyfin's guide still lists it, in blocks, so it isn't empty there."
      : v === "auto" ? (music ? "This is a music channel, so the guide lists it in blocks." : "Listed program by program (it isn't a music channel).") : "";
  };
  if ($("#guide_listing")) { $("#guide_listing").addEventListener("change", glDraw); if ($("#mu_on")) $("#mu_on").addEventListener("change", glDraw); glDraw(); }
  if ($("#gl_table")) {          // on the guide channel: every channel's guide listing in one place
    api("GET", "channels").then((list) => {
      const rows = list.filter((c) => c.type !== "guide").sort((a, b) => a.number - b.number);
      $("#gl_table").innerHTML = rows.map((c) => `<div class="row bkrow"><img src="${esc(c.logo_url)}" alt="" style="width:44px;height:28px;object-fit:contain">
        <div style="flex:1;min-width:160px"><b>${esc(c.number)}</b> ${nm(c.name)}${(c.music || {}).enabled ? ' <span class="badge">🎵 Music</span>' : ""}</div>
        <select data-gl="${esc(c.id)}">${GUIDE_LISTING.map(([v, l]) => `<option value="${v}" ${(c.guide_listing || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>`).join("");
      $$("[data-gl]").forEach((sel) => (sel.onchange = async (e) => {
        e.stopPropagation();
        try { await api("PUT", "channels/" + sel.dataset.gl, { guide_listing: sel.value }); toast("Saved: the guide updates within a minute"); }
        catch (err) { toast(err.message, true); }
      }));
    }).catch((e) => ($("#gl_table").textContent = e.message));
  }
  const muDraw = () => {
    if (!$("#mu_on")) return;
    const on = $("#mu_on").checked, st = $("#mu_style").value;
    $("#mu_opts").style.display = on ? "" : "none";
    const pgOn = on && $("#pg_on").checked, ps = $("#pg_style").value, place = $("#pg_place").value;
    $("#pg_on").closest("label").style.display = on ? "" : "none";
    $("#pg_on").closest("label").previousElementSibling.style.display = on ? "" : "none";
    $("#pg_opts").style.display = pgOn ? "" : "none";
    $$(".pg_t").forEach((el) => (el.style.display = ps !== "bar" ? "" : "none"));
    $$(".pg_b").forEach((el) => (el.style.display = ps !== "time" ? "" : "none"));
    $$(".pg_c").forEach((el) => (el.style.display = place === "corner" ? "" : "none"));
    $$(".pg_w").forEach((el) => (el.style.display = (place === "corner" || place === "credits") && ps !== "time" ? "" : "none"));
    $("#pg_color").style.display = $("#pg_colsel").value === "custom" ? "" : "none";
    $$(".mu_c").forEach((el) => (el.style.display = st !== "ticker" ? "" : "none"));
    $$(".mu_t").forEach((el) => (el.style.display = st !== "corner" ? "" : "none"));
  };
  if ($("#mu_on")) {
    ["#mu_on", "#mu_style", "#pg_on", "#pg_style", "#pg_place", "#pg_colsel"].forEach((s) => $(s).addEventListener("change", muDraw));
    muDraw();
  }
  let dirty = false;
  let editSeq = 0;
  function markDirty() {
    editSeq++;
    $("#chtabs .tab.active")?.classList.add("changed");     // a dot on the tab with unsaved changes
    if (dirty) return;
    dirty = true;
    $("#save").textContent = "Save changes";
    $("#save").classList.add("dirty");
    $("#unsaved").style.display = "";
  }
  const pickerBits = /-(q|list|type|yt|ytn|ytmin|ytmax)$/;
  ["input", "change"].forEach((ev) => $(".editor").addEventListener(ev, (e) => {
    if (e.target.matches("input, select, textarea") && !pickerBits.test(e.target.id || "") && !e.target.closest("[data-nodirty]") &&
      !["logofile", "hlfile", "pv_slide"].includes(e.target.id)) {
      markDirty();
    }
  }));
  // ---- tabs
  const TABS = $$("#chtabs .tab").map((b) => b.dataset.tab);
  const showTab = (t) => {
    if (!TABS.includes(t)) t = TABS[0];
    $$("#chtabs .tab").forEach((b) => { b.classList.toggle("active", b.dataset.tab === t); b.setAttribute("aria-selected", String(b.dataset.tab === t)); });
    $$(".editor > .stack > .card[data-tab]").forEach((c) => (c.style.display = c.dataset.tab === t ? "" : "none"));
    const stacks = $$(".editor > .stack");
    stacks.forEach((st) => (st.style.display = [...st.children].some((c) => c.style.display !== "none") ? "" : "none"));
    $(".editor").classList.toggle("single", stacks.filter((x) => x.style.display !== "none").length < 2);
    try { sessionStorage.setItem("jfb-chtab", t); } catch { /* private mode */ }
  };
  $$("#chtabs .tab").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
  let firstTab = "appearance";
  try { firstTab = sessionStorage.getItem("jfb-chtab") || firstTab; } catch { /* private mode */ }
  showTab(firstTab);
  $$(".corners button").forEach((x) => x.addEventListener("click", markDirty));
  leaveGuard = (silent) => !dirty || saving || (!silent && confirm("This channel has unsaved changes. Leave without saving?"));
  if (pictures) {          // the pictures tab: folders, what they hold, a few of them
    const drawPaths = () => {
      $("#px_paths").innerHTML = pxPaths.length ? pxPaths.map((p, i) => `<span class="chip"><span data-noi18n>${esc(p)}</span>`
        + `<button type="button" data-pxrm="${i}" title="Remove" aria-label="Remove">✕</button></span>`).join("")
        : `<span class="sub">No folders yet: add one below.</span>`;
      $$("[data-pxrm]").forEach((b) => (b.onclick = () => { pxPaths.splice(+b.dataset.pxrm, 1); drawPaths(); markDirty(); }));
    };
    const addPath = (p) => { p = (p || "").trim(); if (p && !pxPaths.includes(p)) { pxPaths.push(p); drawPaths(); markDirty(); } $("#px_add_path").value = ""; };
    $("#px_add").onclick = () => addPath($("#px_add_path").value);
    $("#px_add_path").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); addPath($("#px_add_path").value); } };
    $("#px_browse").onclick = () => browseFolder(pxPaths[pxPaths.length - 1] || "", addPath, "pictures");
    $("#px_mbrowse").onclick = () => browseFolder($("#music_path").value.trim(), (p) => { $("#music_path").value = p; markDirty(); });
    $("#px_tlen").oninput = () => ($("#px_tlen_val").textContent = `${$("#px_tlen").value} s`);
    const tlen = () => { $("#px_tlen").closest("label").style.display = $("#px_trans").value === "cut" ? "none" : ""; };
    $("#px_trans").addEventListener("change", tlen); tlen();
    drawPaths();
    const yr = (t) => new Date(t * 1000).getFullYear();
    const found = async (wait) => {
      try {
        const d = await api("GET", `channels/${ch.id}/pictures${wait ? "?wait=1" : ""}`);
        const bits = [];
        if (d.count) bits.push(`✓ ${d.count.toLocaleString(LOC)} picture${d.count === 1 ? "" : "s"} found`);
        if (d.count && d.oldest) bits.push(`taken ${yr(d.oldest)}${yr(d.newest) !== yr(d.oldest) ? `–${yr(d.newest)}` : ""}`);
        else if (pxPaths.length && !d.busy) bits.push("⚠ No pictures found there yet.");
        if (d.busy) bits.push("Reading the folders…");
        if ((d.missing || []).length) bits.push(`⚠ Can't find: ${d.missing.map(esc).join(", ")}`);
        if (!pxPaths.length) bits.push("Save after adding folders to see what's in them.");
        $("#px_found").innerHTML = bits.map((b) => `<span>${b}</span>`).join(" · ");
        $("#px_thumbs").innerHTML = (d.sample || []).map((p) => `<img loading="lazy" alt="" title="${esc(p)}" src="/api/channels/${ch.id}/picture_thumb?path=${encodeURIComponent(p)}">`).join("");
        if (d.busy) setTimeout(() => found(false), 3000);
      } catch (e) { $("#px_found").textContent = e.message; }
    };
    found(true);
    pxRefresh = () => found(true);
  }
  if (!drawn) {
    wireSourcePicker("src", sources, markDirty); wireSourcePicker("exc", exclude, markDirty); wireSourcePicker("fil", fillers, markDirty);
    wireSourcePicker("brk", brSources, markDirty); wireSourcePicker("bmp", buSources, markDirty);
    api("GET", "bumpers").then((list) => {
      const ids = new Set(bu.ids || []);
      $("#bu_list").innerHTML = list.length ? list.map((b) => `<label class="check"><input type="checkbox" data-bump="${b.id}" ${ids.has(b.id) ? "checked" : ""}>
        ${nm(b.name)} <span class="badge">${esc(KIND_LABEL[b.kind] || b.kind)}</span></label>`).join("") : '<span class="sub">No text bumpers yet.</span>';
    });
  }
  $$(".corners").forEach((box) => $$("button", box).forEach((b) => (b.onclick = () => {
    $$("button", box).forEach((x) => x.classList.remove("on")); b.classList.add("on");
  })));
  const corner = (id) => ($(`[data-corner=${id}] button.on`) || {}).dataset?.pos;

  const collect = () => {
    const d = { crt: { style: $("#crt_style").value, strength: $("#crt_strength").value, shape: $("#crt_shape").value },
      resolution: $("#ch_res").value, video_codec: $("#ch_codec").value, video_bitrate_kbps: Math.max(0, +$("#ch_kbps").value || 0),
      name: $("#name").value.trim() || "Channel", number: parseFloat($("#number").value) || ch.number,
      group: $("#group").value.trim(), type: $("#type").value, enabled: $("#enabled").checked, kids: $("#kids").checked,
      ...($("#guide_listing") ? { guide_listing: $("#guide_listing").value, guide_block_title: $("#guide_block_title").value.trim(),
        guide_block_minutes: +$("#guide_block_minutes").value } : {}) };
    if ($("#screen_off")) d.screen_off_minutes = +$("#screen_off").value || 0;
    if (pictures) {
      d.music_path = $("#music_path").value.trim();
      d.pictures = { paths: [...pxPaths], subfolders: $("#px_sub").checked, seconds: Math.max(2, +$("#px_secs").value || 8),
        order: $("#px_order").value, transition: $("#px_trans").value, transition_seconds: +$("#px_tlen").value,
        motion: $("#px_motion").value, fit: $("#px_fit").value, caption: $("#px_cap").value, caption_position: $("#px_cap_pos").value };
      d.logo = { ...logo, position: corner("logo"), size_percent: +$("#logo_size").value, opacity: +$("#logo_opacity").value / 100 };
      d.theme = $("#theme").value;
      d.clock = { enabled: $("#clock_on").checked, position: corner("clock"), format: $("#clock_fmt").value, size_percent: +$("#clock_size").value,
        bg_opacity: +$("#clock_bg").value, font: $("#clock_font").value, color: $("#clock_color").value, opacity: +$("#clock_op").value,
        outline: $("#clock_outline").value, shadow: $("#clock_shadow").checked };
      return d;
    }
    if (guide) {
      d.music_path = $("#music_path").value.trim();
      if ($("#guide_scroll_speed")) d.guide_scroll_speed = +$("#guide_scroll_speed").value;
      if (weather) d.weather = { ...WX, location: { mode: $("#wx_mode").value, zip: $("#wx_zip").value.trim(), country: ($("#wx_country").value.trim() || "US").toUpperCase(),
          query: $("#wx_query").value.trim(), lat: $("#wx_lat").value.trim() === "" ? null : +$("#wx_lat").value, lon: $("#wx_lon").value.trim() === "" ? null : +$("#wx_lon").value,
          name: $("#wx_name").value.trim() },
        units: $("#wx_units").value, slides: $$("[data-wxslide]").filter((x) => x.checked).map((x) => x.dataset.wxslide),
        slide_seconds: Math.max(5, +$("#wx_secs").value || 10), radar_frames: +$("#wx_frames").value, alerts: $("#wx_alerts").checked,
        radar_zoom_local: +$("#wx_z_local").value, radar_zoom_regional: +$("#wx_z_regional").value, radar_zoom_future: +$("#wx_z_future").value,
        radar_min_dbz: $("#wx_mindbz").value === "all" ? "all" : +$("#wx_mindbz").value,
        crawl: $("#wx_crawl").checked, crawl_speed: +$("#wx_speed").value };
      d.clock = { ...clock, format: $("#guide_clock_fmt").value };
      d.theme = $("#theme").value; d.guide_font = $("#guide_font").value; d.guide_display_font = $("#guide_display_font").value;
      d.header_logo = { ...hl, mode: $("#hl_mode").value, size: +$("#hl_size").value, recolor: $("#hl_recolor").checked };
      if ($("[data-gh]")) d.guide_header = ghRead();
      return d;
    }
    Object.assign(d, { sources, exclude, filler_sources: fillers,
      item_types: $$("[data-itype]").filter((x) => x.checked).map((x) => x.dataset.itype),
      include_specials: $("#include_specials").checked, min_minutes: +$("#min_minutes").value || 0,
      max_minutes: +$("#max_minutes").value || 0, order: $("#order").value, no_repeat_show: $("#no_repeat_show").checked,
      balance: poolBalance(), slots: slots.map((s) => ({ ...s })),
      blocks: blocks.map((b) => ({ ...b })), regular_block: $("#regular_block") ? $("#regular_block").value : (ch.regular_block || ""),
      padding_minutes: +$("#padding_minutes").value,
      audio_language: $("#audio_language").value, normalize_audio: $("#normalize_audio").checked,
      subtitles: { mode: $("#sub_mode").value, language: $("#sub_lang").value, size: $("#sub_size").value, font: $("#sub_font").value,
        style: $("#sub_style").value, outline: $("#sub_outline").value, programs_only: $("#sub_prog").checked, youtube: $("#sub_yt").value,
        prefetch: $("#sub_pre").checked },
      music_path: $("#music_path").value.trim(),
      logo: { ...logo, position: corner("logo"), size_percent: +$("#logo_size").value, opacity: +$("#logo_opacity").value / 100 },
      theme: $("#theme").value,
      clock: { enabled: $("#clock_on").checked, position: corner("clock"), format: $("#clock_fmt").value, size_percent: +$("#clock_size").value,
        bg_opacity: +$("#clock_bg").value, font: $("#clock_font").value, color: $("#clock_color").value, opacity: +$("#clock_op").value,
        outline: $("#clock_outline").value, shadow: $("#clock_shadow").checked },
      ...($("#mu_on") ? { music: { enabled: $("#mu_on").checked, style: $("#mu_style").value, corner_position: $("#mu_cpos").value,
        corner_when: $("#mu_when").value, corner_details: $("#mu_details").checked, ticker_position: $("#mu_tpos").value,
        show_next: $("#mu_next").checked, visualizer: $("#mu_viz").checked,
        progress: { enabled: $("#pg_on").checked, style: $("#pg_style").value, time_format: $("#pg_fmt").value, place: $("#pg_place").value,
          corner: $("#pg_corner").value, width: $("#pg_width").value, thickness: $("#pg_thick").value, text_size: $("#pg_text").value,
          when: $("#pg_when").value, color: $("#pg_colsel").value === "custom" ? $("#pg_color").value : $("#pg_colsel").value } } } : {}),
      up_next: { enabled: $("#un_on").checked, seconds_before_end: +$("#un_before").value || 90, duration: +$("#un_dur").value || 12 },
      breaks: { enabled: $("#br_on").checked, sources: brSources, interval_minutes: +$("#br_interval").value || 8,
        length_seconds: +$("#br_len").value || 120, min_tail_minutes: +$("#br_tail").value, max_per_program: +$("#br_max").value || 0,
        episodes: $("#br_eps").checked, movies: $("#br_movies").checked, use_chapters: $("#br_ch").checked, show_graphics: $("#br_gfx").checked,
        split: $("#br_split").checked, split_over_seconds: Math.max(20, +$("#br_split_over").value || 90) },
      bumpers: { enabled: $("#bu_on").checked, ids: $$("[data-bump]").filter((x) => x.checked).map((x) => x.dataset.bump), sources: buSources,
        every_breaks: +$("#bu_every").value || 1, into_break: $("#bu_into").checked, out_of_break: $("#bu_out").checked, between_programs: $("#bu_between").checked,
        show_graphics: $("#bu_gfx").checked },
      recap: { enabled: $("#rc_on").checked, every: +$("#rc_every").value || 1, seconds: Math.max(5, Math.min(30, +$("#rc_secs").value || 10)) } });
    if (!d.item_types.length) d.item_types = ["Movie", "Episode"];
    return d;
  };
  let saving = false;
  const refreshPanels = () => {
    if (!$("#chtabs") || location.hash !== `#/channel/${ch.id}`) return;
    if (pxRefresh) return pxRefresh();
    loadSchedule(); loadPool && loadPool(); loadSlots && loadSlots();
  };
  const save = async (quiet) => {
    const d = collect();
    const typeChanged = d.type !== ch.type;
    const btn = $("#save"), seq = editSeq;
    saving = true;
    btn.disabled = true; btn.classList.add("busy"); btn.innerHTML = '<span class="spin"></span> Saving…';
    let r;
    try { r = await api("PUT", "channels/" + ch.id, d); }
    finally {
      saving = false;
      if (btn.isConnected) { btn.disabled = false; btn.classList.remove("busy"); btn.textContent = dirty ? "Save changes" : "Save"; }
    }
    if (editSeq !== seq) {            // more changes came in while saving: they still need a save
      if (btn.isConnected) { btn.textContent = "Save changes"; btn.classList.add("dirty"); }
    } else dirty = false;
    if (btn.isConnected && !dirty) {
      $$("#chtabs .tab.changed").forEach((b) => b.classList.remove("changed"));
      btn.textContent = "Save"; btn.classList.remove("dirty"); $("#unsaved").style.display = "none";
      $("h1").textContent = `${d.number} · ${d.name}`;
    }
    ch.slots = d.slots;
    if (d.blocks) { ch.blocks = d.blocks; ch.regular_block = d.regular_block; }
    if (r && r.rebuilding) {
      trackReplan(ch.id, d.name, refreshPanels);
      if (!quiet) toast("Saved. The schedule is being updated in the background: you can leave this page.");
    } else if (!quiet) toast("Saved");
    if (typeChanged) route();
    loadStatus();
    return d;
  };
  $("#save").onclick = async () => { try { await save(); refreshPanels(); } catch (e) { toast(e.message, true); } };
  $("#castbtn").onclick = () => castDialog(ch.id, `${ch.number} ${ch.name}`);
  if ($("#sub_style")) {        // (the outline is for white-with-outline; the box has none)
    const subLook = () => { $("#sub_outline_l").style.display = $("#sub_style").value === "box" ? "none" : ""; };
    $("#sub_style").addEventListener("input", subLook); subLook();
  }
  if ($("#sub_check")) $("#sub_check").onclick = async () => {
    $("#sub_result").textContent = "Checking…";
    try {
      const r = await api("GET", `channels/${ch.id}/subtitles`);
      const tracks = (r.tracks || []).map((t) => `${esc(t.title || t.lang || "?")} <span class="badge">${esc(t.lang || "no language")}</span> <span class="badge">${esc(t.codec)}${t.text ? "" : " · picture"}${t.forced ? " · forced" : ""}${t.external ? " · separate file" : ""}</span>`);
      $("#sub_result").innerHTML = `<b>${r.ok ? "✅" : "⚠️"} ${esc(r.title || "")}</b>: ${esc(r.reason)}` +
        (r.audio ? `<br>Audio language: ${esc(r.audio)}` : "") +
        (tracks.length ? `<br>Subtitle tracks ${r.youtube ? "YouTube has" : "the media server reports"}:<br>• ${tracks.join("<br>• ")}` : "") +
        (r.libass === false ? "<br>⚠️ This ffmpeg can't draw text subtitles (no libass). Point Settings → ffmpeg path at Jellyfin's ffmpeg." : "");
    } catch (e) { $("#sub_result").textContent = e.message; }
  };
  const drawClock = () => {
    if (!$("#clock_sample")) return;
    const span = $("#clock_sample span"), bg = +$("#clock_bg").value / 100, op = +$("#clock_op").value / 100;
    const ol = $("#clock_outline").value, c = $("#clock_color").value;
    sampleFont(span, resolveFont($("#clock_font").value, chTheme().fonts.clock), clockSample($("#clock_fmt").value));
    const w = ol === "thick" ? 4 : ol === "thin" ? 2 : 0;
    span.style.cssText += `;color:${c};opacity:${op};padding:2px 10px;background:rgba(0,0,0,${bg / Math.max(op, .01)});` +
      `text-shadow:${[w ? `-${w}px -${w}px 0 #000, ${w}px -${w}px 0 #000, -${w}px ${w}px 0 #000, ${w}px ${w}px 0 #000, 0 ${w}px 0 #000, 0 -${w}px 0 #000, ${w}px 0 0 #000, -${w}px 0 0 #000` : "",
        $("#clock_shadow").checked ? "3px 3px 2px rgba(0,0,0,.6)" : ""].filter(Boolean).join(",") || "none"}`;
    const v = +$("#clock_bg").value;
    $("#clock_bg_val").textContent = v === 0 ? "0% (just the time)" : v === 100 ? "100% (solid black)" : v + "%";
    $("#clock_op_val").textContent = $("#clock_op").value + "%";
  };
  const refreshThemeFonts = () => {   // the "Theme default (…)" options follow the theme picker
    const T = chTheme();
    [["#clock_font", T.fonts.clock, { clock: true }], ["#guide_font", T.fonts.guide], ["#guide_display_font", T.fonts.guide_display]].forEach(([sel, f, o]) => {
      const el = $(sel); if (el) { const v = el.value; el.innerHTML = fontOptions(v, f, o); }
    });
    drawClock(); drawGuideSample();
  };
  const drawGuideSample = () => {
    if (!$("#guide_sample")) return;
    const T = chTheme();
    sampleFont($("#guide_sample"), resolveFont($("#guide_font").value, T.fonts.guide));
  };
  $("#theme").onchange = refreshThemeFonts;
  $$("#clock_font, #clock_color, #clock_op, #clock_bg, #clock_outline, #clock_shadow, #clock_fmt").forEach((x) => x.addEventListener("input", drawClock));
  $$("#guide_font").forEach((x) => x.addEventListener("input", drawGuideSample));
  $$("[data-preset]").forEach((b) => (b.onclick = () => {
    const p = CLOCK_PRESETS[b.dataset.preset];
    $("#clock_font").value = p.font; $("#clock_color").value = p.color; $("#clock_op").value = p.opacity; $("#clock_bg").value = p.bg_opacity;
    $("#clock_outline").value = p.outline; $("#clock_shadow").checked = p.shadow; $("#clock_fmt").value = p.format;
    if (p.size_percent) $("#clock_size").value = p.size_percent;
    if (!$("#clock_on").checked) $("#clock_on").checked = true;
    drawClock(); markDirty();
  }));
  refreshThemeFonts();
  const picSync = () => {             // Picture quality: what's being sent now, and the notes that go with the choices
    const tt = (x, ...v) => (window.t ? window.t(x, ...v) : x.replace(/\{(\d)\}/g, (m, i) => v[+i]));
    const v = ch.video || {}, res = $("#ch_res").value, hevc = $("#ch_codec").value === "hevc";
    const saved = res === (ch.resolution || "") && $("#ch_codec").value === (ch.video_codec || "") && (+$("#ch_kbps").value || 0) === (+ch.video_bitrate_kbps || 0);
    const bits = [];
    if (saved && v.resolution) {
      bits.push(tt("Now: {0}, {1}, about {2} kbps.", RES_NAMES[v.resolution] || v.resolution, v.codec === "hevc" ? "HEVC" : "H.264", Number(v.kbps).toLocaleString()));
      if (v.source === "auto") bits.push(tt("Auto chose this size from the channel's shows."));
      if (v.source === "pending") bits.push(tt("Auto hasn't looked at this channel's shows yet: it will when the channel next starts."));
      if (v.wanted_codec === "hevc" && v.codec !== "hevc") bits.push(tt("HEVC can't be made on this computer ({0}), so the channel is sent as H.264.", v.problem || "no HEVC encoder"));
      else if (v.problem) bits.push(tt("The chosen encoder can't make this picture ({0}); a fallback is used.", v.problem));
    } else if (!saved) bits.push(tt("Save to see what the channel will send."));
    $("#pic_now").textContent = bits.join(" ");
    $("#pic_auto").style.display = res === "auto" ? "" : "none";
    $("#pic_hevc").style.display = hevc ? "" : "none";
    const big = res === "3840x2160" || res === "2560x1440" || (res === "" && /^(3840|2560)x/.test(stationRes)) || (saved && /^(3840|2560)x/.test(v.resolution || ""));
    $("#pic_big").style.display = big ? "" : "none";
  };
  ["ch_res", "ch_codec", "ch_kbps"].forEach((k) => $("#" + k).addEventListener("input", picSync));
  picSync();
  let crtSeq = 0, crtDeb;
  const crtSync = () => {              // the CRT card: its options and a test picture, only while a look is chosen
    const style = $("#crt_style").value, T_ = (x) => (window.t ? window.t(x) : x);
    $$(".crt_on").forEach((el) => (el.style.display = style ? "" : "none"));
    if (!style) return;
    $("#crt_note").textContent = T_(CRT_NOTES[style]);
    clearTimeout(crtDeb);
    crtDeb = setTimeout(async () => {
      const my = ++crtSeq;
      try {
        const url = await apiImage(`channels/${ch.id}/crt.jpg`, { crt: { style, strength: $("#crt_strength").value, shape: $("#crt_shape").value } });
        if (my === crtSeq && $("#crt_pv")) $("#crt_pv img").src = url;
      } catch (e) { if (my === crtSeq) $("#crt_note").textContent = e.message; }
    }, 150);
  };
  ["crt_style", "crt_strength", "crt_shape"].forEach((k) => $("#" + k).addEventListener("input", crtSync));
  crtSync();
  const guideLive = async () => {      // the guide channel: render the unsaved settings
    const body = { guide_header: ghRead(), header_logo: { ...hl, mode: $("#hl_mode").value, size: +$("#hl_size").value, recolor: $("#hl_recolor").checked },
      theme: $("#theme")?.value, guide_font: $("#guide_font")?.value, guide_display_font: $("#guide_display_font")?.value,
      clock: { ...clock, format: $("#guide_clock_fmt")?.value || clock.format } };
    const seq = (guideLive.seq = (guideLive.seq || 0) + 1);
    try {
      const url = await apiImage(`channels/${ch.id}/preview.jpg`, body);
      if (seq !== guideLive.seq) return URL.revokeObjectURL(url);      // a newer one is on its way
      const img = new Image();
      img.onload = () => { $("#pv").innerHTML = ""; $("#pv").appendChild(img); URL.revokeObjectURL(url); };
      img.alt = "Guide preview"; img.src = url;
    } catch (e) { $("#pv").innerHTML = `<div class="hint">${esc(e.message)}</div>`; }
  };
  if (guide && !weather) {
    let t = 0;
    const soon = () => { clearTimeout(t); t = setTimeout(guideLive, 250); };
    wireGuideLayout(soon);
    ["#hl_mode", "#hl_size", "#hl_recolor", "#theme", "#guide_font", "#guide_display_font", "#guide_clock_fmt"].forEach((q) => {
      const el = $(q); if (el) { el.addEventListener("input", soon); el.addEventListener("change", soon); }
    });
    $("#pv").classList.add("sticky");
    guideLive();
  }
  $("#preview").onclick = async () => {
    if (guide && !weather) return guideLive();
    $("#pv").innerHTML = '<div class="hint">Rendering…</div>';
    const img = new Image();
    img.onload = () => { $("#pv").innerHTML = ""; $("#pv").appendChild(img); };
    img.onerror = async () => {
      let msg = "Preview failed"; try { msg = (await (await fetch(img.src)).json()).error; } catch { }
      $("#pv").innerHTML = `<div class="hint">${esc(msg)}</div>`;
    };
    img.src = `/api/channels/${ch.id}/preview.jpg?t=${Date.now()}` + ($("#pv_slide") ? "&slide=" + $("#pv_slide").value : "");
  };
  if (weather) {
    // radar zoom sliders: say roughly how much ground each map covers (depends on the output resolution and latitude)
    let zoomLat = +WXL.lat || 38, mapW = 1176;
    const zoomText = () => $$("[data-zv]").forEach((el) => {
      const z = +$(`#wx_z_${el.dataset.zv}`).value;
      const miles = mapW / (512 * 2 ** z) * 360 * 69.17 * Math.cos(zoomLat * Math.PI / 180);
      const metric = ($("#wx_units")?.value || WX.units) === "metric";
      const v = metric ? miles * 1.609 : miles, u = metric ? "km" : "miles";
      el.textContent = `about ${v >= 100 ? Math.round(v / 10) * 10 : Math.round(v)} ${u} across` + (z > 7 ? " (radar enlarged)" : "");
    });
    $$("[id^=wx_z_]").forEach((r) => r.addEventListener("input", zoomText));
    api("GET", "settings").then((st) => {
      const [w, h] = String(st.resolution || "1280x720").split("x").map(Number);
      if (w && h) mapW = w - 104 * (h / 720);
      zoomText();
    }).catch(zoomText);
    zoomText();
    const modeVis = () => $$(".wxm").forEach((el) => (el.style.display = el.dataset.m === $("#wx_mode").value ? "" : "none"));
    $("#wx_mode").addEventListener("change", modeVis); modeVis();
    $("#wx_check").onclick = async () => {
      $("#wx_result").textContent = "Looking it up…";
      try {
        const r = await api("GET", `channels/${ch.id}/weather`);
        if (!r.location) throw new Error(r.error || "Couldn't find the location");
        if (r.location.lat) { zoomLat = +r.location.lat; zoomText(); }
        const L = r.location;
        $("#wx_result").innerHTML = `📍 <b>${esc(L.name)}${L.region ? ", " + esc(L.region) : ""}</b> ${esc(L.country || "")} (${L.lat.toFixed(2)}, ${L.lon.toFixed(2)}, from ${esc(L.source)})` +
          (r.now ? ` · now <b>${esc(r.now)}</b>` : "") + (r.alerts ? ` · ⚠ ${r.alerts} alert(s)` : "") +
          (r.forecast_age_min !== undefined ? ` · forecast ${r.forecast_age_min < 2 ? "just updated" : r.forecast_age_min + " min old"}` : "") +
          (r.radar_age_min !== undefined ? ` · newest radar ${r.radar_age_min} min old` : "") +
          (Object.keys(r.errors || {}).length ? `<br>⚠ ${esc(Object.entries(r.errors).map(([k, v]) => k + ": " + v).join(" · "))}` : "");
      } catch (e) { $("#wx_result").textContent = "❌ " + e.message; }
    };
  }
  $("#restart").onclick = async () => { await api("POST", `channels/${ch.id}/restart`); toast("Stream restarting (viewers stay connected)"); };
  if ($("#export_ch")) $("#export_ch").onclick = () => {
    if (dirty) return toast("Save your changes first: the export is what's saved.", true);
    exportDialog(ch);
  };
  $("#delete").onclick = async () => {
    if (!confirm(`Delete channel ${ch.number} “${ch.name}”?`)) return;
    await api("DELETE", "channels/" + ch.id); location.hash = "#/channels";
  };
  const wireLogo = () => {
    $("#upload").onclick = () => $("#logofile").click();
    $("#logofile").onchange = async (ev) => {
      const f = ev.target.files[0]; if (!f) return;
      try { await save(true); await api("POST", `channels/${ch.id}/logo`, undefined, f); toast("Logo uploaded"); route(); }
      catch (e) { toast(e.message, true); }
    };
    if ($("#rmlogo")) $("#rmlogo").onclick = async () => { await api("DELETE", `channels/${ch.id}/logo`); route(); };
  };
  wireLogo();
  if (guide) {
    const hlShow = () => {
      const m = $("#hl_mode").value;
      $("#hl_custom").style.display = m === "custom" ? "" : "none";
      $("#hl_recolor_l").style.display = m === "channel" || m === "custom" ? "" : "none";
      $("#hl_size").closest("label").style.display = m === "none" ? "none" : "";
    };
    $("#hl_mode").addEventListener("change", hlShow); hlShow();
    $("#hl_size").addEventListener("input", () => ($("#hl_size_val").textContent = $("#hl_size").value + "%"));
    $("#hl_upload").onclick = () => $("#hlfile").click();
    $("#hlfile").onchange = async (ev) => {
      const f = ev.target.files[0]; if (!f) return;
      try { await save(true); await api("POST", `channels/${ch.id}/header_logo`, undefined, f); toast("Corner logo uploaded"); route(); }
      catch (e) { toast(e.message, true); }
    };
    if ($("#hl_rm")) $("#hl_rm").onclick = async () => { await save(true); await api("DELETE", `channels/${ch.id}/header_logo`); route(); };
  }
  if (!drawn) {
    $("#skip").onclick = async () => {
      $("#skip").disabled = true;
      try { const r = await api("POST", `channels/${ch.id}/skip`); toast(r.skipped ? `Skipped “${r.skipped}”` : "Nothing on to skip"); loadSchedule(); }
      catch (e) { toast(e.message, true); } finally { setTimeout(() => ($("#skip").disabled = false), 1500); }
    };
    $("#rebuild_now").onclick = async () => {
      if (!confirm("Start a brand-new schedule right now? What's on will be replaced.")) return;
      $("#rebuild_now").disabled = true;
      try { await save(true); await api("POST", `channels/${ch.id}/rebuild_now`); trackReplan(ch.id, ch.name, refreshPanels); toast("Starting a new schedule now: re-reading the library…"); }
      catch (e) { toast(e.message, true); } finally { $("#rebuild_now").disabled = false; }
    };
    $("#rc_prev").onclick = async () => {          // the recap card as it would look now (theme and schedule as last saved)
      const img = $("#rc_pv img");
      try {
        const r = await fetch(`/api/channels/${id}/recap.jpg?t=${Date.now()}`, { headers: { "X-Unlock": unlockTok() } });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "The preview couldn't be made.");
        if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
        img.src = URL.createObjectURL(await r.blob()); $("#rc_pv").style.display = "";
      } catch (e) { toast(e.message, true); }
    };
    $("#rebuild").onclick = async () => {
      $("#rebuild").disabled = true;
      try { await save(true); await api("POST", `channels/${ch.id}/rebuild`); trackReplan(ch.id, ch.name, refreshPanels); toast("Rebuilding the schedule: re-reading the library…"); }
      catch (e) { toast(e.message, true); } finally { $("#rebuild").disabled = false; }
    };
  }
  // ---- commercial compilations: status of the ad finder, and a contact sheet of what it found
  const openComp = new Set();
  async function loadComp() {
    const box = $("#br_comp");
    if (!box || !document.body.contains(box)) return;
    let d;
    try { d = await api("GET", `channels/${ch.id}/commercials`); } catch { return; }
    if (!document.body.contains(box)) return;
    if (!d.files.length) { box.innerHTML = br.enabled && brSources.length ? `<p class="sub">${d.spots} commercials in rotation.</p>` : ""; return; }
    const done = d.files.filter((f) => f.state === "done");
    const busy = d.files.filter((f) => f.state === "scanning" || f.state === "queued");
    const head = `<div class="row"><b>${d.files.length} compilation${d.files.length > 1 ? "s" : ""}</b>
      <span class="sub">${done.reduce((n, f) => n + (f.mode === "whole" ? 1 : f.spots.length), 0)} ads found · ${d.spots} commercials in rotation${busy.length ? ` · scanning ${busy.length} more` : ""}${d.refreshing ? " · adding new ones…" : ""}</span></div>`;
    const row = (f) => {
      let st;
      if (f.state === "scanning") st = `<span class="badge">scanning ${f.progress || 0}%</span>`;
      else if (f.state === "queued" || f.state === "new") st = '<span class="badge">waiting to scan</span>';
      else if (f.state === "failed") st = `<span class="badge err" title="${esc(f.error)}">couldn't scan</span>`;
      else if (f.mode === "whole") st = `<span class="badge">played whole${f.duration > 600 ? " (too long: skipped)" : ""}</span>`;
      else st = `<span class="badge ok">${f.spots.length} ad${f.spots.length > 1 ? "s" : ""}</span>${f.method === "chapters" ? ' <span class="sub">from chapters</span>' : ""}`;
      const sheet = openComp.has(f.id) && f.state === "done" && f.mode !== "whole" ? `<div class="spotsheet">${f.spots.map(([a, b], n) => {
        const len = b - a, odd = !Object.keys({ 10: 1, 15: 1, 20: 1, 30: 1, 45: 1, 60: 1, 90: 1, 120: 1 }).some((s) => Math.abs(len - s) <= 1.5);
        return `<figure class="${odd ? "odd" : ""}"><img loading="lazy" src="/api/commercials/${f.id}/thumb.jpg?t=${(a + Math.min(1.5, len / 3)).toFixed(2)}" alt="">
          <figcaption>#${n + 1} · ${fmtLen(len)}<span class="sub"> at ${fmtLen(a)}</span></figcaption></figure>`;
      }).join("")}</div><p class="sub">One picture from the start of each ad. Odd lengths are outlined: usually two ads glued together or an ad cut in two. If a file came out badly, “Don't split” plays it as one piece (only if it's 10 minutes or less).</p>` : "";
      return `<div class="comprow"><div class="row"><span class="t">${nm(f.title)}</span><span class="sub">${fmtLen(f.duration)}</span>${st}<span class="spacer"></span>
        ${f.state === "done" && f.mode !== "whole" ? `<button class="btn small" data-cview="${f.id}">${openComp.has(f.id) ? "Hide" : "Review"}</button>` : ""}
        ${f.state === "done" || f.state === "failed" ? `<button class="btn small" data-crescan="${f.id}">Rescan</button>` : ""}
        <button class="btn small" data-cmode="${f.id}" data-to="${f.mode === "whole" ? "auto" : "whole"}">${f.mode === "whole" ? "Split it" : "Don't split"}</button></div>${sheet}</div>`;
    };
    box.innerHTML = head + d.files.map(row).join("");
    $$("[data-cview]", box).forEach((b) => (b.onclick = () => { openComp.has(b.dataset.cview) ? openComp.delete(b.dataset.cview) : openComp.add(b.dataset.cview); loadComp(); }));
    $$("[data-crescan]", box).forEach((b) => (b.onclick = async () => { await api("POST", `commercials/${b.dataset.crescan}/rescan`); loadComp(); }));
    $$("[data-cmode]", box).forEach((b) => (b.onclick = async () => { await api("POST", `commercials/${b.dataset.cmode}/mode`, { mode: b.dataset.to }); loadComp(); }));
    if (busy.length || d.refreshing) setTimeout(loadComp, 3000);
  }
  if (!drawn) loadComp();
  // ---- time slots
  const DAYN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const SLOT_ORDER = { sequential: "In order: the next episode each time", shuffle: "Shuffle: everything once before repeats", random: "Random" };
  const SLOT_LEAD = { fit: "Start on time: whatever's before it ends early (a shorter show or filler fills the gap)",
    cut: "Start on time: cut off whatever is playing", late: "Wait for the show that's on to finish (the slot starts late)" };
  const SLOT_OVER = { fit: "End on time: don't start anything that would run past the end", finish: "Let the last one finish, even past the end time",
    cut: "Cut off at the end time" };
  let SLOTINFO = {}, editing = -1, editCopy = null;
  const hm2min = (s) => { const [h, m] = (s || "0:0").split(":").map(Number); return h * 60 + m; };
  const fmtHM = (s) => { const [h, m] = (s || "0:0").split(":").map(Number); return new Date(2000, 0, 1, h % 24, m).toLocaleTimeString(LOC, { hour: "numeric", minute: "2-digit" }); };
  const daysText = (d) => { const k = [...d].sort().join("");
    return k === "0123456" ? "Every day" : k === "01234" ? "Mon–Fri" : k === "56" ? "Weekends" : k === "" ? "No days picked" : [...d].sort().map((x) => DAYN[x]).join(", "); };
  const blockOf = (s) => s.block && blocks.find((b) => b.id === s.block);
  const slotName = (s) => s.name || (SLOTINFO[s.id] && SLOTINFO[s.id].label) || (blockOf(s) ? "🧩 " + blockOf(s).name : "") ||
    s.sources.map((x) => x.name).join(", ") || "New time slot";
  const slotWhen = (s) => (s.repeat === "once" ? (s.date ? new Date(s.date + "T12:00").toLocaleDateString(LOC, { weekday: "short", month: "short", day: "numeric", year: "numeric" }) : "No date picked") : daysText(s.days)) +
    " · " + (s.play === "one" ? `at ${fmtHM(s.start)}, one ${s.order === "sequential" ? "episode" : "program"}` : `${fmtHM(s.start)} – ${fmtHM(s.end)}`);
  function slotRanges(s) {    // [[weekday, startMin, endMin]] in "minutes of the week", for overlap warnings
    if (!s.enabled || s.repeat === "once") return [];
    const a = hm2min(s.start), b = s.play === "one" ? a + 30 : (hm2min(s.end) <= a ? hm2min(s.end) + 1440 : hm2min(s.end));
    return s.days.map((d) => [d * 1440 + a, d * 1440 + b]);
  }
  const maraWindow = (s) => { if (!s.date) return null; const a = new Date(`${s.date}T${s.start || "20:00"}`); return [a, new Date(a.getTime() + (s.hours || 4) * 3600e3)]; };
  function maraTakesOver(m) {     // regular time slots a marathon takes over: [[name, Date]]
    const w = maraWindow(m), out = [];
    if (!w || !m.enabled) return out;
    for (const o of slots) {
      if (o.kind === "marathon" || !o.enabled) continue;
      for (let d = new Date(w[0].getTime() - 86400e3); d < w[1]; d = new Date(d.getTime() + 86400e3)) {
        const ds = d.toLocaleDateString("en-CA");
        if (o.repeat === "once" ? o.date !== ds : !o.days.includes((d.getDay() + 6) % 7) || (o.from_date && ds < o.from_date) || (o.until_date && ds > o.until_date)) continue;
        const st = new Date(`${ds}T${o.start}`); let en = o.play === "one" ? new Date(st.getTime() + 1800e3) : new Date(`${ds}T${o.end === "24:00" ? "23:59" : o.end}`);
        if (en <= st) en = new Date(en.getTime() + 86400e3);
        if (st < w[1] && w[0] < en) { out.push([slotName(o), st, o]); break; }
      }
    }
    return out;
  }
  function slotWarnings(i) {
    const s = slots[i], w = [];
    if (s.kind === "marathon") {
      const win = maraWindow(s), now = new Date();
      if (!s.sources.length) w.push("Pick the show.");
      if (!win) w.push("Pick a date.");
      else if (win[1] < now) w.push("This marathon is over. You can delete it.");
      else if (win[0] - now > 7.05 * 86400e3) w.push("Marathons can be scheduled up to 7 days ahead.");
      slots.forEach((o, j) => {
        if (j === i || o.kind !== "marathon" || !o.enabled || !s.enabled) return;
        const a = maraWindow(o);
        if (a && win && a[0] < win[1] && win[0] < a[1]) w.push(`Overlaps the “${slotName(o)}” marathon: the one that starts first plays.`);
      });
      for (const [n, at] of maraTakesOver(s)) w.push(`Takes over the “${n}” time slot (${fmtDay(at / 1000)} ${fmtTime(at / 1000)}).`);
      const inf = SLOTINFO[s.id];
      if (inf && s.sources.length && !inf.items && !dirty) w.push("Nothing found on the media server for this yet.");
      return w;
    }
    if (s.block && !blockOf(s)) w.push("The programming block this slot played was deleted: pick what plays.");
    else if (!s.sources.length && !s.block) w.push("Pick what plays in this slot.");
    if (s.repeat === "weekly" && !s.days.length) w.push("Pick at least one day.");
    if (s.repeat === "once" && !s.date) w.push("Pick a date.");
    if (s.play === "fill" && s.start === s.end) w.push("Start and end are the same time.");
    const mine = slotRanges(s);
    slots.forEach((o, j) => {
      if (j === i || o.kind === "marathon") return;
      const hit = slotRanges(o).some(([a, b]) => mine.some(([c, d]) => [[0], [7 * 1440], [-7 * 1440]].some(([sh]) => c + sh < b && a < d + sh)));
      if (hit) w.push(`Overlaps “${slotName(o)}”. When they overlap, the one that starts first plays and the other is skipped that day${o.play === "one" || s.play === "one" ? "" : ""}.`);
    });
    for (const m of slots) {
      if (m.kind !== "marathon" || !s.enabled) continue;
      const hit = maraTakesOver(m).find((x) => x[2] === s);
      if (hit) w.push(`The “${slotName(m)}” marathon takes over this slot on ${fmtDay(hit[1] / 1000)}.`);
    }
    const inf = SLOTINFO[s.id];
    if (inf && s.sources.length && !inf.items && !dirty) w.push("Nothing found on the media server for this yet.");
    return w;
  }
  function drawSlots() {
    if (!$("#slotlist")) return;
    const reg = slots.map((s, i) => [s, i]).filter(([s]) => s.kind !== "marathon");
    const mar = slots.map((s, i) => [s, i]).filter(([s]) => s.kind === "marathon");
    $("#maralist").innerHTML = mar.length ? mar.map(([s, i]) => maraRow(s, i)).join("") :
      '<p class="sub">No marathons scheduled.</p>';
    $("#slotlist").innerHTML = reg.length ? reg.map(([s, i]) => {
      const inf = SLOTINFO[s.id] || {}, warn = slotWarnings(i);
      const next = (inf.airings || [])[0];
      if (s.block) inf.items = 0;           // a block's collections: counted on the Programming blocks card
      return `<div class="slotrow ${s.enabled ? "" : "off"} ${editing === i ? "editing" : ""}">
        <label class="check" title="On / off"><input type="checkbox" data-slon="${i}" ${s.enabled ? "checked" : ""}></label>
        <div class="slotmain"><b>${esc(slotName(s))}</b>${s.yaml ? ' <span class="badge" title="From an imported schedule file: importing again replaces it">file</span>' : ""} <span class="sub">${esc(slotWhen(s))}</span>
          <div class="sub">${s.block ? "Programming block" : s.play === "fill" ? esc(SLOT_ORDER[s.order].split(":")[0]) : ""}${inf.items ? `${s.play === "fill" ? " · " : ""}${inf.items} item${inf.items > 1 ? "s" : ""} (${inf.hours} h)` : ""}${s.exclusive ? " · only in this slot" : ""}</div>
          ${next && s.enabled ? `<div class="sub">Next: <b>${fmtDay(next.start)} ${fmtTime(next.start)}</b> · ${next.programs.map((p) => esc(p.subtitle ? `${p.subtitle}${p.title && s.order !== "sequential" ? " " + p.title : ""}` : p.title)).join(", ")}</div>` : ""}
          ${inf.episodes && s.enabled ? `<div class="sub" data-nodirty>Next episode: <select data-slnext="${i}" class="small">${inf.episodes.map((e) =>
            `<option value="${esc(e.id)}" ${e.id === inf.next_id ? "selected" : ""}>${esc(e.label)}</option>`).join("")}</select></div>` : ""}
          ${warn.map((x) => `<div class="sub warn">⚠ ${esc(x)}</div>`).join("")}</div>
        <div class="row" style="gap:6px"><button class="btn small" data-sled="${i}">Edit</button><button class="btn small" data-sldel="${i}" title="Delete">✕</button></div></div>`;
    }).join("") : '<p class="sub">No time slots yet: this channel plays its regular programming around the clock.</p>';
    $$("[data-slon]").forEach((x) => (x.onchange = () => { slots[+x.dataset.slon].enabled = x.checked; markDirty(); drawSlots(); }));
    $$("[data-sled]").forEach((x) => (x.onclick = () => openSlot(+x.dataset.sled)));
    $$("[data-sldel]").forEach((x) => (x.onclick = () => {
      const i = +x.dataset.sldel;
      if (!confirm(`Delete ${slots[i].kind === "marathon" ? "the marathon" : "the time slot"} “${slotName(slots[i])}”?`)) return;
      slots.splice(i, 1); if (editing === i) closeSlot(); else if (editing > i) editing--;
      markDirty(); drawSlots();
    }));
    $$("[data-slnext]").forEach((x) => (x.onchange = async () => {
      const s = slots[+x.dataset.slnext];
      if (dirty) { toast("Save your changes first, then pick the next episode", true); drawSlots(); return; }
      try {
        const r = await api("POST", `channels/${ch.id}/slots/${encodeURIComponent(s.id)}/next`, { id: x.value });
        SLOTINFO = Object.fromEntries(r.map((z) => [z.id, z])); drawSlots(); loadSchedule();
        toast("Next episode set: the schedule after what's on now was re-planned");
      } catch (e) { toast(e.message, true); }
    }));
  }
  function maraRow(s, i) {
    const inf = SLOTINFO[s.id] || {}, warn = slotWarnings(i), win = maraWindow(s), now = new Date();
    const when = win ? `${fmtDay(win[0] / 1000)} ${fmtTime(win[0] / 1000)} – ${win[1].toDateString() === win[0].toDateString() ? "" : fmtDay(win[1] / 1000) + " "}${fmtTime(win[1] / 1000)}` : "No date picked";
    let status = "";
    if (win && s.enabled) {
      if (now >= win[0] && now < win[1]) status = `<b class="live">● On now</b>, until ${fmtTime(win[1] / 1000)}`;
      else if (now < win[0]) { const m = Math.round((win[0] - now) / 60000);
        status = `Starts in ${m >= 1440 ? Math.floor(m / 1440) + " day" + (m >= 2880 ? "s" : "") + " " : ""}${Math.floor(m % 1440 / 60)} h ${m % 60} min`; }
      else status = "Finished";
    }
    const eps = inf.episodes || [], first = eps.find((e) => e.id === s.start_id) || eps[0];
    const plan = (inf.airings || []).flatMap((a) => a.programs);
    return `<div class="slotrow ${s.enabled ? "" : "off"} ${editing === i ? "editing" : ""}">
      <label class="check" title="On / off"><input type="checkbox" data-slon="${i}" ${s.enabled ? "checked" : ""}></label>
      <div class="slotmain"><b>${esc(slotName(s))}</b> <span class="sub">${esc(when)} · ${s.hours} hour${s.hours > 1 ? "s" : ""}</span>
        <div class="sub">${status}${inf.items ? ` · ${inf.items} episode${inf.items > 1 ? "s" : ""} (${inf.hours} h)` : ""} · ${s.order === "shuffle" ? "shuffled" : first ? "starts with " + esc(first.label) : "in order"}${s.breaks ? "" : " · no commercials"}</div>
        ${plan.length ? `<div class="sub">Planned: ${plan.slice(0, 4).map((p) => esc(p.subtitle || p.title)).join(", ")}${plan.length > 4 ? ` … ${esc(plan[plan.length - 1].subtitle || plan[plan.length - 1].title)} (${plan.length} in all)` : ""}</div>` : ""}
        ${warn.map((x) => `<div class="sub warn">⚠ ${esc(x)}</div>`).join("")}</div>
      <div class="row" style="gap:6px"><button class="btn small" data-sled="${i}">Edit</button><button class="btn small" data-sldel="${i}" title="Delete">✕</button></div></div>`;
  }
  function maraForm(s) {
    const today = new Date(), max = new Date(today.getTime() + 7 * 86400e3);
    return `<div class="form">
      ${sourcePicker("sl", "Which show", "Usually a single series. A collection or a playlist works too.")}
      <label class="f">Day<input type="date" id="sl_date" value="${esc(s.date)}" min="${today.toLocaleDateString("en-CA")}" max="${max.toLocaleDateString("en-CA")}"></label>
      <label class="f">Starts at<input type="time" id="sl_start" value="${esc(s.start)}"></label>
      <label class="f wide">How long: <b id="sl_hours_v"></b><input type="range" id="sl_hours" min="1" max="24" step="1" value="${s.hours || 4}">
        <span class="row sub" style="justify-content:space-between"><span>1 hour</span><span>24 hours</span></span></label>
      <label class="f wide">Start with<select id="sl_first"><option value="">The first episode</option></select>
        <span class="sub" id="sl_first_note">Pick the show first.</span></label>
      <label class="f wide" id="mr_order_w">Order<select id="sl_order"><option value="sequential">In order, from there</option><option value="shuffle" ${s.order === "shuffle" ? "selected" : ""}>Shuffled</option></select></label>
      <label class="f wide">When it's time to start<select id="sl_lead">${Object.entries(SLOT_LEAD).map(([k, v]) => `<option value="${k}" ${s.lead_in === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f wide">If the last episode would run past the end<select id="sl_over">${Object.entries(SLOT_OVER).map(([k, v]) => `<option value="${k}" ${s.overrun === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="check wide"><input type="checkbox" id="sl_breaks" ${s.breaks ? "checked" : ""}> Commercial breaks during the marathon (the channel's own break settings)</label>
    </div>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="sl_done">Done</button><button class="btn" id="sl_cancel">Cancel</button>
      <span class="sub">Then <b>Save</b> the channel to put it on the schedule.</span></div>`;
  }
  async function loadFirstEpisodes(s) {
    const sel = $("#sl_first"), note = $("#sl_first_note");
    if (!sel) return;
    const src = s.sources[0];
    if (!src) { sel.innerHTML = '<option value="">The first episode</option>'; note.textContent = "Pick the show first."; return; }
    note.textContent = "Loading episodes…";
    try {
      const eps = await api("GET", `media/episodes?type=${encodeURIComponent(src.type)}&id=${encodeURIComponent(src.id)}&name=${encodeURIComponent(src.name || "")}&server=${src.server || "jellyfin"}`);
      if (!$("#sl_first")) return;
      sel.innerHTML = '<option value="">The first episode</option>' + eps.map((e) => `<option value="${esc(e.id)}" ${e.id === s.start_id ? "selected" : ""}>${esc(e.label)} (${e.minutes} min)</option>`).join("");
      const mins = eps.reduce((a, e) => a + e.minutes, 0);
      note.textContent = `${eps.length} episode${eps.length === 1 ? "" : "s"}, about ${Math.round(mins / 60)} hours in all${mins / 60 < (s.hours || 4) ? ": shorter than the marathon, so it starts over from the beginning when it runs out" : ""}.`;
    } catch (e) { note.textContent = e.message; }
  }
  function slotForm(s) {
    return `<div class="form">
      <label class="f wide">Name (optional, shown in this list)<input type="text" id="sl_name" value="${esc(s.name)}" placeholder="e.g. Prime time Simpsons"></label>
      ${blocks.some((b) => !b.hidden || b.id === s.block) ? `<label class="f wide">What plays<select id="sl_block"><option value="">A show, collection or playlist (pick below)</option>
        ${blocks.filter((b) => !b.hidden || b.id === s.block).map((b) => `<option value="${esc(b.id)}" ${s.block === b.id ? "selected" : ""}>🧩 Programming block: ${esc(b.name)}</option>`).join("")}</select>
        <span class="sub">A block starts from its first segment at the start time; its shows keep their places from one airing to the next.</span></label>` : ""}
      <div class="wide" id="sl_src_w">${sourcePicker("sl", "What plays", "A series, a collection, a playlist, a genre… anything you can add to a channel. It doesn't have to be in the channel's regular programming.")}</div>
      <label class="f">Repeats<select id="sl_repeat"><option value="weekly">Every week</option><option value="once" ${s.repeat === "once" ? "selected" : ""}>Just once</option></select></label>
      <label class="f" id="sl_date_w">Date<input type="date" id="sl_date" value="${esc(s.date)}"></label>
      <div class="wide" id="sl_days_w"><h3>Days</h3><div class="row" style="gap:6px;flex-wrap:wrap">
        ${DAYN.map((d, i) => `<button type="button" class="btn small ${s.days.includes(i) ? "primary" : ""}" data-sday="${i}">${d}</button>`).join("")}
        <span class="sub" style="margin:0 4px">or</span>
        <button type="button" class="btn small" data-sdays="01234">Mon–Fri</button><button type="button" class="btn small" data-sdays="56">Weekends</button>
        <button type="button" class="btn small" data-sdays="0123456">Every day</button></div></div>
      <label class="f">Plays<select id="sl_play"><option value="fill">From the start time to the end time</option>
        <option value="one" ${s.play === "one" ? "selected" : ""}>One episode or movie at the start time (a block: once through)</option></select></label>
      <label class="f">Starts at<input type="time" id="sl_start" value="${esc(s.start)}"></label>
      <label class="f" id="sl_end_w">Ends at<input type="time" id="sl_end" value="${esc(s.end === "24:00" ? "00:00" : s.end)}"><span class="sub">Earlier than the start = past midnight</span></label>
      <label class="f wide" id="sl_order_w">Order<select id="sl_order">${Object.entries(SLOT_ORDER).map(([k, v]) => `<option value="${k}" ${s.order === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f wide">When it's time to start<select id="sl_lead">${Object.entries(SLOT_LEAD).map(([k, v]) => `<option value="${k}" ${s.lead_in === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f wide" id="sl_over_w">If the next one would run past the end<select id="sl_over">${Object.entries(SLOT_OVER).map(([k, v]) => `<option value="${k}" ${s.overrun === k ? "selected" : ""}>${v}</option>`).join("")}</select>
        <span class="sub">Leftover time before the end gets the channel's filler and an “Up Next” card.</span></label>
      <label class="check wide"><input type="checkbox" id="sl_breaks" ${s.breaks ? "checked" : ""}> Commercial breaks during the slot (the channel's own break settings)</label>
      <label class="check wide"><input type="checkbox" id="sl_excl" ${s.exclusive ? "checked" : ""}> Only show this in its time slot <span class="sub">(take it out of the channel's regular programming)</span></label>
      <details class="wide" id="sl_range_w" ${s.from_date || s.until_date ? "open" : ""}><summary class="sub">Only between certain dates (e.g. a holiday season)</summary>
        <div class="row" style="gap:12px;margin-top:8px"><label class="f">From<input type="date" id="sl_from" value="${esc(s.from_date)}"></label>
        <label class="f">Until<input type="date" id="sl_until" value="${esc(s.until_date)}"></label></div></details>
    </div>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="sl_done">Done</button><button class="btn" id="sl_cancel">Cancel</button>
      <span class="sub">Then <b>Save</b> the channel to put it on the schedule.</span></div>`;
  }
  function openSlot(i) {
    editing = i; editCopy = JSON.parse(JSON.stringify(slots[i]));
    const s = slots[i], mara = s.kind === "marathon", ed = $(mara ? "#maraed" : "#sloted");
    ed.innerHTML = mara ? maraForm(s) : slotForm(s); ed.style.display = "";
    if (mara) {
      if (!s.sources.length) $("#sl-type").value = "series";
      wireSourcePicker("sl", s.sources, () => { if (s.sources.length > 1) s.sources.splice(0, s.sources.length - 1); markDirty(); drawSlots(); loadFirstEpisodes(s); });
      const msync = () => {
        s.date = $("#sl_date").value; s.start = $("#sl_start").value || "20:00"; s.hours = +$("#sl_hours").value; s.start_id = $("#sl_first").value;
        s.order = $("#sl_order").value; s.lead_in = $("#sl_lead").value; s.overrun = $("#sl_over").value; s.breaks = $("#sl_breaks").checked;
        const w = maraWindow(s);
        $("#sl_hours_v").textContent = `${s.hours} hour${s.hours > 1 ? "s" : ""}${w ? `, until ${w[1].toDateString() === w[0].toDateString() ? "" : fmtDay(w[1] / 1000) + " "}${fmtTime(w[1] / 1000)}` : ""}`;
        drawSlots();
      };
      $$("input, select", ed).forEach((x) => { if (!/^sl-/.test(x.id)) x.addEventListener(x.type === "range" ? "input" : "change", msync); });
      $("#sl_done").onclick = closeSlot;
      $("#sl_cancel").onclick = () => { if (editCopy) slots[editing] = editCopy; if (editCopy && editCopy._new) slots.splice(editing, 1); closeSlot(); };
      msync(); loadFirstEpisodes(s); ed.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    wireSourcePicker("sl", s.sources, () => { markDirty(); drawSlots(); });
    const sync = () => {
      s.name = $("#sl_name").value.trim(); s.repeat = $("#sl_repeat").value; s.date = $("#sl_date").value; s.play = $("#sl_play").value;
      s.start = $("#sl_start").value || "20:00"; s.end = $("#sl_end").value || "21:00"; s.order = $("#sl_order").value; s.lead_in = $("#sl_lead").value;
      s.overrun = $("#sl_over").value; s.breaks = $("#sl_breaks").checked; s.exclusive = $("#sl_excl").checked;
      s.from_date = $("#sl_from").value; s.until_date = $("#sl_until").value;
      if ($("#sl_block")) { if ($("#sl_block").value) s.block = $("#sl_block").value; else delete s.block; }
      $("#sl_src_w").style.display = s.block ? "none" : ""; $("#sl_order_w").style.display = s.block ? "none" : "";
      $("#sl_excl").closest("label").style.display = s.block ? "none" : "";
      const once = s.repeat === "once", one = s.play === "one";
      $("#sl_date_w").style.display = once ? "" : "none"; $("#sl_days_w").style.display = once ? "none" : "";
      $("#sl_range_w").style.display = once ? "none" : ""; $("#sl_end_w").style.display = one ? "none" : ""; $("#sl_over_w").style.display = one ? "none" : "";
      drawSlots();
    };
    $$("input, select", ed).forEach((x) => { if (!/^sl-/.test(x.id)) x.addEventListener(x.type === "text" ? "input" : "change", sync); });
    const days = () => $$("[data-sday]").forEach((b) => b.classList.toggle("primary", s.days.includes(+b.dataset.sday)));
    $$("[data-sday]").forEach((b) => (b.onclick = () => { const d = +b.dataset.sday; s.days = s.days.includes(d) ? s.days.filter((x) => x !== d) : [...s.days, d].sort(); days(); markDirty(); drawSlots(); }));
    $$("[data-sdays]").forEach((b) => (b.onclick = () => { s.days = b.dataset.sdays.split("").map(Number); days(); markDirty(); drawSlots(); }));
    $("#sl_done").onclick = closeSlot;
    $("#sl_cancel").onclick = () => { if (editCopy) slots[editing] = editCopy; if (editCopy && editCopy._new) slots.splice(editing, 1); closeSlot(); };
    sync(); ed.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function closeSlot() {
    if (editing >= 0 && slots[editing]) delete slots[editing]._new;
    editing = -1; editCopy = null;
    for (const x of ["#sloted", "#maraed"]) { $(x).style.display = "none"; $(x).innerHTML = ""; }
    drawSlots();
  }
  async function loadSlots() {
    if (guide || !$("#slotlist")) return;
    try { SLOTINFO = Object.fromEntries((await api("GET", `channels/${ch.id}/slots`)).map((z) => [z.id, z])); } catch { /* shown as plain list */ }
    drawSlots();
  }
  if (!drawn) {
    $("#slot_add").onclick = () => {
      if (editing >= 0) closeSlot();
      slots.push({ id: "ts" + Date.now().toString(36), enabled: true, name: "", sources: [], repeat: "weekly", days: [0, 1, 2, 3, 4], date: "",
        from_date: "", until_date: "", start: "20:00", end: "21:00", play: "fill", order: "sequential", lead_in: "fit", overrun: "fit",
        breaks: true, exclusive: false, _new: true });
      markDirty(); openSlot(slots.length - 1);
      $("#sl_cancel").onclick = () => { slots.pop(); closeSlot(); };
    };
    $("#mara_add").onclick = () => {
      if (editing >= 0) closeSlot();
      const d = new Date(Date.now() + 86400e3);
      slots.push({ id: "mr" + Date.now().toString(36), kind: "marathon", enabled: true, name: "", sources: [], repeat: "once", days: [],
        date: d.toLocaleDateString("en-CA"), from_date: "", until_date: "", start: "20:00", end: "", hours: 4, start_id: "", play: "fill",
        order: "sequential", lead_in: "fit", overrun: "fit", breaks: true, exclusive: false, _new: true });
      markDirty(); openSlot(slots.length - 1);
      $("#sl_cancel").onclick = () => { slots.pop(); closeSlot(); };
    };
    drawSlots(); loadSlots();
  }

  // ---- programming blocks (advanced)
  const B_ORDER = { sequential: "In order (episode 1, 2, 3…)", rotate: "Take turns between its shows, each keeping its place (lockstep)",
    shuffle: "Shuffle: everything once before repeats", random: "Random", fixed: "Exactly the items I pick, in that order" };
  const B_END = { loop: "Start it over by itself", drop: "Leave it out until everything else that can run out has, then start the block over",
    restart: "Start everything in the block over together: every show from its first episode (keeps shows lined up)" };
  const B_ROLE = { program: "Program", interstitial: "Interstitial: a promo, bumper or short (no breaks, not listed as a program)" };
  let blkEdit = -1, blkCopy = null, segEdit = -1;
  const EPS = {};            // source -> [{id, label}] (for picking exact items and where to start)
  const srcKey = (x) => `${x.server || "jellyfin"}|${x.type}|${x.id}`;
  async function segItems(seg) {
    const out = [];
    for (const x of seg.sources) {
      if (x.type === "youtube") continue;
      const k = srcKey(x);
      if (!EPS[k]) {
        try { EPS[k] = await api("GET", `media/episodes?server=${x.server || "jellyfin"}&type=${x.type}&id=${encodeURIComponent(x.id)}&name=${encodeURIComponent(x.name || "")}`); }
        catch { EPS[k] = []; }
      }
      out.push(...EPS[k]);
    }
    return out;
  }
  const itemLabel = (id) => { for (const v of Object.values(EPS)) { const e = v.find((x) => x.id === id); if (e) return e.label; } return null; };
  const segWhat = (g) => g.label || g.sources.map((x) => x.name).join(" + ") || "nothing picked yet";
  const segText = (g) => `${g.minutes ? `${g.minutes} min of ` : g.order === "fixed" && g.count >= g.items.length ? "" : `${g.count} × `}${segWhat(g)}` +
    (g.order === "rotate" ? " (taking turns)" : g.order === "shuffle" ? " (shuffled)" : g.order === "random" ? " (random)" : g.order === "fixed" ? ` (${g.items.length} picked)` : "") +
    (g.role === "interstitial" ? " ✦" : "");
  const blkUses = (b) => slots.filter((s) => s.block === b.id);
  function blockWarnings(b) {
    const w = [];
    if (!b.segments.length) w.push("Add at least one segment.");
    b.segments.forEach((g, n) => {
      if (!g.sources.length) w.push(`Segment ${n + 1}: pick what it plays.`);
      if (g.order === "fixed" && !g.items.length) w.push(`Segment ${n + 1}: pick the items to play.`);
    });
    if (b.segments.length && !b.segments.some((g) => g.role === "program")) w.push("Only interstitials: the guide shows no programs while this block is on.");
    return w;
  }
  function drawRegular() {
    const sel = $("#regular_block");
    if (!sel) return;
    const cur = sel.options.length ? sel.value : (ch.regular_block || "");
    const shown = blocks.filter((b) => !b.hidden);
    sel.innerHTML = `<option value="">Standard: the Programming settings above (recommended)</option>` +
      shown.map((b) => `<option value="${esc(b.id)}" ${cur === b.id ? "selected" : ""}>🧩 Block: ${esc(b.name)}</option>`).join("");
    if (!shown.some((b) => b.id === cur)) sel.value = "";
    const b = blocks.find((x) => x.id === sel.value);
    const note = $("#reg_blk_note");
    note.style.display = b ? "" : "none";
    if (b) note.innerHTML = `🧩 <b>Regular programming comes from the block “${esc(b.name)}”</b> (Programming blocks, below). What plays, the order and
      airtime balancing set here aren't used while it is; start times, filler, audio and subtitles still apply.`;
  }
  function drawBlocks() {
    if (!$("#blklist")) return;
    drawRegular();
    const reg = $("#regular_block").value;
    const shown = blocks.map((b, i) => [b, i]).filter(([b]) => !b.hidden);
    $("#blklist").innerHTML = shown.length ? shown.map(([b, i]) => {
      const uses = blkUses(b), warn = blockWarnings(b);
      return `<div class="slotrow ${blkEdit === i ? "editing" : ""}"><div class="slotmain"><b>${nm(b.name)}</b>
        ${reg === b.id ? '<span class="badge ok">Regular programming</span>' : ""}${uses.length ? ` <span class="badge">${uses.length} time slot${uses.length > 1 ? "s" : ""}</span>` : ""}
        <div class="sub">${b.segments.map((g) => esc(segText(g))).join(" → ") || "No segments yet"}${b.between?.length ? ` · between programs: ${esc(b.between.map((x) => x.name).join(", "))}` : ""}</div>
        ${warn.map((x) => `<div class="sub warn">⚠ ${esc(x)}</div>`).join("")}</div>
        <div class="row" style="gap:6px"><button class="btn small" data-bked="${i}">Edit</button><button class="btn small" data-bkdup="${i}" title="Copy" aria-label="Copy">⧉</button><button class="btn small" data-bkdel="${i}" title="Delete" aria-label="Delete">✕</button></div></div>`;
    }).join("") : '<p class="sub">No blocks yet.</p>';
    const hid = blocks.filter((b) => b.hidden).length;
    if (hid) $("#blklist").insertAdjacentHTML("beforeend", `<p class="sub">Plus ${hid} airing${hid > 1 ? "s" : ""} from an imported schedule file (in Time slots).</p>`);
    $$("[data-bked]").forEach((x) => (x.onclick = () => openBlock(+x.dataset.bked)));
    $$("[data-bkdup]").forEach((x) => (x.onclick = () => {
      const c = JSON.parse(JSON.stringify(blocks[+x.dataset.bkdup]));
      c.id = "bk" + Date.now().toString(36); c.name += " (copy)"; delete c.hidden;
      blocks.push(c); markDirty(); drawBlocks();
    }));
    $$("[data-bkdel]").forEach((x) => (x.onclick = () => {
      const i = +x.dataset.bkdel, b = blocks[i], uses = blkUses(b);
      if (!confirm(`Delete the block “${b.name}”?` + (uses.length ? `\n\n${uses.length} time slot${uses.length > 1 ? "s play" : " plays"} it; ${uses.length > 1 ? "they" : "it"} will need something else to play.` : "")
        + ($("#regular_block").value === b.id ? "\n\nIt's the regular programming: the channel goes back to the standard settings." : ""))) return;
      if (blkEdit === i) closeBlock();
      blocks.splice(i, 1); markDirty(); drawBlocks(); drawSlots();
    }));
  }
  function segForm(g) {
    return `<div class="form">
      ${sourcePicker("sg", "What it plays", "Any channel source. Segments of this block with the same sources share their place (show A, a promo, show A again plays A1, then A2).")}
      <label class="f wide">Label (optional)<input type="text" id="sg_label" value="${esc(g.label)}" placeholder="e.g. Station promos"></label>
      <label class="f">Kind<select id="sg_role">${Object.entries(B_ROLE).map(([k, v]) => `<option value="${k}" ${g.role === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label class="f">Each time round<span class="row" style="gap:6px"><input type="number" id="sg_n" min="1" max="${g.minutes ? 720 : 50}" value="${g.minutes || g.count}" style="width:90px">
        <select id="sg_unit"><option value="count">item(s)</option><option value="minutes" ${g.minutes ? "selected" : ""}>minutes' worth</option></select></span></label>
      <label class="f wide">Order<select id="sg_order">${Object.entries(B_ORDER).map(([k, v]) => `<option value="${k}" ${g.order === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <div class="wide" id="sg_fixed_w"><h3>Items, in order</h3><div class="chips" id="sg_items"></div>
        <div class="searchbox" style="margin-top:8px"><select id="sg_itempick" class="big" aria-label="Item to add"><option value="">Loading…</option></select><button type="button" class="btn small" id="sg_itemadd">Add</button></div></div>
      <label class="f wide" id="sg_start_w">A fresh start begins at<select id="sg_start"><option value="">The first episode</option></select></label>
      <label class="f wide">When it runs out<select id="sg_end">${Object.entries(B_END).map(([k, v]) => `<option value="${k}" ${g.on_end === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label class="check wide" id="sg_breaks_w"><input type="checkbox" id="sg_breaks" ${g.breaks ? "checked" : ""}> Commercial breaks inside these programs (the channel's own break settings)</label>
    </div><div class="row" style="margin-top:10px"><button class="btn primary small" id="sg_done">Done with this segment</button></div>`;
  }
  function openSeg(n) {
    const b = blocks[blkEdit], g = b.segments[n];
    segEdit = n; drawSegs();
    const ed = $("#sged");
    ed.innerHTML = segForm(g); ed.style.display = "";
    const drawItems = () => {
      $("#sg_items").innerHTML = g.items.length ? g.items.map((id, k) => `<span class="chip"><b>${k + 1}</b>${esc(itemLabel(id) || id)}<button type="button" data-it="${k}" aria-label="Remove">×</button></span>`).join("") : '<span class="sub">None yet</span>';
      $$("[data-it]", $("#sg_items")).forEach((x) => (x.onclick = () => { g.items.splice(+x.dataset.it, 1); markDirty(); drawItems(); drawSegs(); }));
    };
    const loadSegItems = async () => {
      const its = g.sources.length ? await segItems(g) : [];
      if (!$("#sg_itempick")) return;
      $("#sg_itempick").innerHTML = `<option value="">${its.length ? `Choose… (${its.length})` : g.sources.length ? "Nothing found" : "Pick what it plays first"}</option>` +
        its.map((e) => `<option value="${esc(e.id)}">${esc(e.label)}</option>`).join("");
      $("#sg_start").innerHTML = `<option value="">The first episode</option>` + its.map((e) => `<option value="${esc(e.id)}" ${g.start_id === e.id ? "selected" : ""}>${esc(e.label)}</option>`).join("");
      drawItems();
    };
    wireSourcePicker("sg", g.sources, () => { markDirty(); drawSegs(); loadSegItems(); });
    const sync = () => {
      g.label = $("#sg_label").value.trim(); g.role = $("#sg_role").value; g.order = $("#sg_order").value; g.on_end = $("#sg_end").value;
      g.breaks = g.role === "program" && $("#sg_breaks").checked;
      const v = Math.max(1, Math.round(+$("#sg_n").value || 1));
      if ($("#sg_unit").value === "minutes") { g.minutes = Math.min(720, v); } else { g.minutes = 0; g.count = Math.min(50, v); }
      $("#sg_n").max = g.minutes ? 720 : 50;
      if ($("#sg_start").options.length > 1 || !g.start_id) g.start_id = g.order === "sequential" ? $("#sg_start").value : "";
      $("#sg_fixed_w").style.display = g.order === "fixed" ? "" : "none";
      $("#sg_start_w").style.display = g.order === "sequential" ? "" : "none";
      $("#sg_breaks_w").style.display = g.role === "program" ? "" : "none";
      drawSegs();
    };
    $("#sg_itemadd").onclick = () => {
      const v = $("#sg_itempick").value; if (!v) return;
      g.items.push(v);
      if (!g.minutes && g.count < g.items.length) { g.count = Math.min(50, g.items.length); $("#sg_n").value = g.count; }
      markDirty(); drawItems(); drawSegs();
    };
    $$("input, select", ed).forEach((x) => { if (!/^sg-|^sg_itempick$/.test(x.id)) x.addEventListener(x.type === "text" ? "input" : "change", sync); });
    $("#sg_done").onclick = () => { segEdit = -1; ed.style.display = "none"; ed.innerHTML = ""; drawSegs(); };
    sync(); drawItems(); loadSegItems();
    ed.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function drawSegs() {
    const b = blocks[blkEdit];
    if (!b || !$("#seglist")) return;
    $("#seglist").innerHTML = b.segments.length ? b.segments.map((g, n) => `<div class="slotrow ${segEdit === n ? "editing" : ""}">
      <b style="min-width:22px">${n + 1}</b><div class="slotmain">${esc(segText(g))}<div class="sub">${g.role === "interstitial" ? "Interstitial · " : ""}${esc(B_ORDER[g.order].split(" (")[0].split(":")[0])}${g.on_end !== "loop" ? " · when it runs out: " + (g.on_end === "drop" ? "leave it out" : "restart the block") : ""}</div></div>
      <div class="row" style="gap:6px"><button class="btn small" data-sgup="${n}" ${n ? "" : "disabled"} title="Move up" aria-label="Move up">↑</button><button class="btn small" data-sgdn="${n}" ${n < b.segments.length - 1 ? "" : "disabled"} title="Move down" aria-label="Move down">↓</button>
      <button class="btn small" data-sged="${n}">Edit</button><button class="btn small" data-sgdel="${n}" title="Delete" aria-label="Delete">✕</button></div></div>`).join("")
      : '<p class="sub">No segments yet: add what this block plays, in order.</p>';
    const mv = (n, d) => { const [x] = b.segments.splice(n, 1); b.segments.splice(n + d, 0, x); if (segEdit === n) segEdit = n + d; else if (segEdit === n + d) segEdit = n; markDirty(); drawSegs(); };
    $$("[data-sgup]").forEach((x) => (x.onclick = () => mv(+x.dataset.sgup, -1)));
    $$("[data-sgdn]").forEach((x) => (x.onclick = () => mv(+x.dataset.sgdn, 1)));
    $$("[data-sged]").forEach((x) => (x.onclick = () => openSeg(+x.dataset.sged)));
    $$("[data-sgdel]").forEach((x) => (x.onclick = () => {
      const n = +x.dataset.sgdel; b.segments.splice(n, 1);
      if (segEdit === n) { segEdit = -1; $("#sged").style.display = "none"; $("#sged").innerHTML = ""; } else if (segEdit > n) segEdit--;
      markDirty(); drawSegs();
    }));
    drawBlocks();
  }
  function openBlock(i) {
    if (blkEdit >= 0) closeBlock();
    blkEdit = i; blkCopy = JSON.parse(JSON.stringify(blocks[i])); segEdit = -1;
    const b = blocks[i];
    b.between = b.between || []; b.between_count = b.between_count ?? (b.between.length ? 1 : 0);
    const ed = $("#blked");
    ed.innerHTML = `<div class="form"><label class="f wide">Block name<input type="text" id="bk_name" value="${esc(b.name)}" placeholder="e.g. Prime Time"></label></div>
      <h3 style="margin-bottom:2px">Segments, in order</h3><p class="sub" style="margin-top:0">After the last one, the block starts again from the top.</p>
      <div id="seglist"></div><div id="sged" class="slotedit" style="display:none"></div>
      <div class="row" style="margin-top:8px;flex-wrap:wrap;gap:6px"><button class="btn small" id="sg_add">+ Add a segment</button>
        <button class="btn small" id="sg_add_promo">+ Add an interstitial (promo, bumper…)</button></div>
      <details style="margin-top:12px" ${b.between.length ? "open" : ""}><summary class="sub">Something between every program (promos, station IDs…)</summary>
        <div class="form" style="margin-top:8px">${sourcePicker("bb", "Between programs", "One of these (shuffled) plays before every program of this block, after the first.")}
        <label class="f">How many each time<input type="number" id="bb_n" min="1" max="5" value="${b.between_count || 1}"></label></div></details>
      <div class="row" style="margin-top:12px"><button class="btn primary" id="bk_done">Done</button><button class="btn" id="bk_cancel">Cancel</button>
        <span class="sub">Then <b>Save</b> the channel.</span></div>`;
    ed.style.display = "";
    wireSourcePicker("bb", b.between, () => { b.between_count = b.between.length ? Math.max(1, +$("#bb_n").value || 1) : 0; markDirty(); drawBlocks(); });
    $("#bb_n").onchange = () => { b.between_count = b.between.length ? Math.max(1, Math.min(5, +$("#bb_n").value || 1)) : 0; };
    $("#bk_name").oninput = () => { b.name = $("#bk_name").value.trim() || "Block"; drawBlocks(); drawSlots(); };
    const add = (role) => {
      b.segments.push({ id: "sg" + Date.now().toString(36), label: "", sources: [], role, count: 1, minutes: 0,
        order: role === "interstitial" ? "shuffle" : "sequential", items: [], start_id: "", on_end: "loop", breaks: role === "program" });
      markDirty(); openSeg(b.segments.length - 1);
    };
    $("#sg_add").onclick = () => add("program");
    $("#sg_add_promo").onclick = () => add("interstitial");
    $("#bk_done").onclick = closeBlock;
    $("#bk_cancel").onclick = () => { if (blkCopy) blocks[blkEdit] = blkCopy; if (blkCopy && blkCopy._new) blocks.splice(blkEdit, 1); closeBlock(); };
    drawSegs(); ed.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function closeBlock() {
    if (blkEdit >= 0 && blocks[blkEdit]) delete blocks[blkEdit]._new;
    blkEdit = -1; blkCopy = null; segEdit = -1;
    $("#blked").style.display = "none"; $("#blked").innerHTML = "";
    drawBlocks(); drawSlots();
  }
  if (!drawn) {
    $("#regular_block").onchange = () => drawBlocks();
    $("#blk_add").onclick = () => {
      blocks.push({ id: "bk" + Date.now().toString(36), name: `Block ${blocks.filter((b) => !b.hidden).length + 1}`, segments: [], between: [], between_count: 0, _new: true });
      markDirty(); openBlock(blocks.length - 1);
    };
    $("#blk_export").onclick = async () => {
      if (dirty) toast("The file has the channel as it was last saved: save first to include your changes.");
      try { await downloadBlob(`/api/channels/${ch.id}/blocks/export`, "schedule.yaml"); } catch (e) { toast(e.message, true); }
    };
    $("#blk_import").onclick = () => blockImportDialog(ch, () => dirty);
    drawBlocks();
  }

  // ---- pool breakdown & airtime balancing
  const PIE = ["#ffb000", "#4f8cff", "#ff5d73", "#34d399", "#a78bfa", "#f97316", "#22d3ee", "#e879f9", "#a3e635", "#fb7185", "#60a5fa", "#fbbf24"];
  const savedBal = ch.balance || {};
  // with balancing on, open on the airtime it's set to give (that's what the weights change), else the pool by hours
  let POOL = null, poolMode = (+savedBal.strength > 0 || Object.values(savedBal.weights || {}).some((v) => Math.abs(v - 1) > 1e-6)) ? "plan" : "hours";
  const balW = { ...(((ch.balance || {}).weights) || {}) };
  function poolBalance() { const w = {}; for (const [k, v] of Object.entries(balW)) if (Math.abs(v - 1) > 1e-6) w[k] = v; return { strength: +($("#bal_strength")?.value || 0), weights: w }; }
  const balanced = () => { const b = poolBalance(); return b.strength > 0 || Object.keys(b.weights).length > 0; };
  function planShares(groups) {       // same maths as the server (scheduler.target_shares)
    const b = poolBalance(), a = b.strength / 100, total = groups.reduce((s, g) => s + g.seconds, 0) || 1;
    const raw = groups.map((g) => { const n = g.seconds / total; return (n > 0 ? n ** (1 - a) : 0) * (b.weights[g.key] ?? 1); });
    const sum = raw.reduce((s, v) => s + v, 0) || 1;
    return raw.map((v) => v / sum);
  }
  const fmtH = (s) => s >= 3600 ? (s / 3600).toFixed(s >= 36000 ? 0 : 1) + " h" : Math.round(s / 60) + " min";
  const wLabel = (m) => "×" + (+m.toFixed(2));
  function drawPool() {
    if (!POOL || !$("#pool_pie")) return;
    const G = POOL.groups;
    $$("[data-pm]").forEach((b) => b.classList.toggle("primary", b.dataset.pm === poolMode));
    $("#bal_val").textContent = +$("#bal_strength").value ? $("#bal_strength").value + "%" : "off";
    if (!G.length) { $("#pool_total").textContent = POOL.loading ? "Reading the library…" : "Nothing in the pool yet: add some sources and save."; $("#pool_pie").innerHTML = ""; $("#pool_legend").innerHTML = ""; return; }
    const plan = planShares(G), totalS = G.reduce((s, g) => s + g.seconds, 0), totalN = G.reduce((s, g) => s + g.items, 0);
    const val = (g, i) => poolMode === "items" ? g.share_items : poolMode === "hours" ? g.share_time : poolMode === "plan" ? (balanced() ? plan[i] : g.share_time) : g.scheduled;
    $("#pool_total").textContent = poolMode === "items" ? `${totalN} items in ${G.length} show${G.length > 1 ? "s" : ""}` :
      poolMode === "hours" ? `${fmtH(totalS)} of programs` : poolMode === "plan" ? (balanced() ? "the airtime each show will get" : "balancing is off: airtime follows the pool")
      : POOL.scheduled_hours ? `what's actually scheduled in the next ${POOL.scheduled_hours} h` : "nothing scheduled yet";
    // pie (slices under 2% are drawn together)
    let a0 = -Math.PI / 2, paths = "", other = 0;
    const arc = (v, color, title) => {
      if (v <= 0) return;
      if (v >= 0.9999) { paths += `<circle r="100" fill="${color}"><title>${esc(title)}</title></circle>`; return; }
      const a1 = a0 + v * 2 * Math.PI, large = v > 0.5 ? 1 : 0;
      paths += `<path d="M0 0 L${100 * Math.cos(a0)} ${100 * Math.sin(a0)} A100 100 0 ${large} 1 ${100 * Math.cos(a1)} ${100 * Math.sin(a1)} Z" fill="${color}"><title>${esc(title)} · ${(v * 100).toFixed(1)}%</title></path>`;
      a0 = a1;
    };
    G.forEach((g, i) => { const v = val(g, i); if (v < 0.02) other += v; else arc(v, PIE[i % PIE.length], g.title); });
    arc(other, "#6b7280", "Others");
    $("#pool_pie").innerHTML = paths + `<circle r="52" fill="var(--panel, #111)"/>`;
    $("#pool_legend").innerHTML = `<table class="pooltab"><tr><th></th><th>Show</th><th>Items</th><th>Hours</th><th title="What the chart shows">${{ items: "% of items", hours: "% of hours", plan: "Airtime goal", sched: "Scheduled" }[poolMode]}</th>${balanced() && poolMode !== "plan" ? '<th title="The share of airtime balancing aims for">Goal</th>' : ""}<th title="More or less airtime for this show, on top of the balancing above">Weight</th></tr>${G.map((g, i) => {
      const m = balW[g.key] ?? 1, share = plan[i], back = balanced() && share > 0 ? g.seconds / share / 86400 : null;
      return `<tr><td><i class="dot" style="background:${val(g, i) < 0.02 ? "#6b7280" : PIE[i % PIE.length]}"></i></td><td class="t" title="${esc(g.title)}">${nm(g.title)}</td>
        <td>${g.items}</td><td>${fmtH(g.seconds)}</td><td><b>${(val(g, i) * 100).toFixed(val(g, i) < 0.1 ? 1 : 0)}%</b></td>
        ${balanced() && poolMode !== "plan" ? `<td class="sub">${(plan[i] * 100).toFixed(plan[i] < 0.1 ? 1 : 0)}%</td>` : ""}
        <td class="w"><span class="wr"><input type="range" min="-2" max="2" step="0.25" value="${Math.log2(m)}" data-bw="${esc(g.key)}" aria-label="Weight for ${esc(g.title)}"><span>${wLabel(m)}</span></span>
        ${back !== null && back < 2 ? `<small class="warn" title="With this much airtime every episode has aired and the show starts over about this often">all of it every ${back < 1 ? Math.max(1, Math.round(back * 24)) + " h" : back.toFixed(1) + " days"}</small>` : ""}</td></tr>`;
    }).join("")}</table>${noRepeatCap(plan)}`;
    $$("[data-bw]").forEach((r) => (r.oninput = () => {
      balW[r.dataset.bw] = 2 ** +r.value;
      r.nextElementSibling.textContent = wLabel(balW[r.dataset.bw]);
      if (poolMode !== "plan") poolMode = "plan";
      drawPool(); markDirty();
    }));
    $("#bal_note").textContent = balanced() ? "Balancing is on." : "Balancing is off (the channel plays the pool as it is).";
  }
  function noRepeatCap(plan) {    // "never twice in a row" means one show can't fill more than every other slot
    if (!$("#no_repeat_show").checked || POOL.groups.length < 2 || !["plan", "sched"].includes(poolMode)) return "";
    const i = plan.findIndex((v) => v > 0.52);
    if (i < 0 || !(balanced() || poolMode === "sched")) return "";
    return `<p class="sub warn">${esc(POOL.groups[i].title)} is set for ${Math.round(plan[i] * 100)}%, but with “Never play the same show twice in a row” on it can only air every other slot (about half the time, depending on running times).</p>`;
  }
  async function loadPool() {
    if (guide || !$("#pool_pie")) return;
    try { POOL = await api("GET", `channels/${ch.id}/breakdown`); } catch (e) { $("#pool_total").textContent = e.message; return; }
    drawPool();
  }
  if (!drawn) {
    $$("[data-pm]").forEach((b) => (b.onclick = () => { poolMode = b.dataset.pm; drawPool(); }));
    $("#bal_strength").addEventListener("input", () => { poolMode = "plan"; drawPool(); });
    $("#bal_reset").onclick = () => { $("#bal_strength").value = 0; for (const k of Object.keys(balW)) delete balW[k]; poolMode = "hours"; drawPool(); markDirty(); };
    loadPool();
  }
  async function loadSchedule() {
    if (drawn) return;
    try {
      const [s, full] = await Promise.all([api("GET", `channels/${ch.id}/schedule?hours=24`), api("GET", "channels/" + ch.id)]);
      const now = Date.now() / 1000;
      if (full.pool) $("#poolinfo").textContent = `${full.pool.items} items (${full.pool.hours} hours) in rotation` +
        (full.pool.fillers ? `, ${full.pool.fillers} fillers` : "") + (full.pool.commercials ? `, ${full.pool.commercials} commercials` : "") +
        (full.pool.video_bumpers ? `, ${full.pool.video_bumpers} video bumpers` : "") + (full.pool.error ? ` — ${full.pool.error}` : "");
      let lastDay = "";
      $("#sched").innerHTML = s.length ? `<table>${s.map((e) => {
        const day = fmtDay(e.start); const hdr = day !== lastDay ? `<tr><td colspan="2" class="sub"><b>${day}</b></td></tr>` : ""; lastDay = day;
        return hdr + `<tr class="${e.start <= now && now < e.end ? "on" : ""}"><td class="t">${fmtTime(e.start)}</td>
          <td>${e.slot ? ((slots.find((x) => x.id === e.slot) || {}).kind === "marathon" ? '<span title="Marathon">🏃</span> ' : '<span title="Time slot">📅</span> ') : ""}<b>${nm(e.title)}</b> <span class="sub">${esc(e.subtitle || "")}</span></td></tr>`;
      }).join("")}</table>` : '<p class="sub">Nothing scheduled — add some sources and save.</p>';
      const on = $("#sched tr.on"); if (on) $("#sched").scrollTop = on.offsetTop - 40;
    } catch (e) { $("#sched").innerHTML = `<p class="sub">${esc(e.message)}</p>`; }
  }
  loadSchedule();
}

// --------------------------------------------------------------------------- bumpers
const KIND_LABEL = { into_break: "Into break", out_of_break: "Back from break", next: "Before next show", any: "Anywhere" };
const VARS = [["show", "the show that's on"], ["episode", "episode title"], ["next", "next show"], ["next_time", "when it starts"],
  ["channel", "channel name"], ["number", "channel number"], ["station", "station name"], ["time", "current time"], ["day", "weekday"]];
const WX_VARS = [["weather", "“41° and light rain”"], ["temp", "temperature now"], ["feels_like", "feels-like temperature"],
  ["conditions", "“light rain”"], ["high", "today's high"], ["low", "today's low"], ["rain_chance", "chance of rain today"],
  ["wind", "wind speed"], ["humidity", "humidity"], ["tomorrow", "tomorrow's conditions"], ["tomorrow_high", "tomorrow's high"],
  ["sunrise", "sunrise time"], ["sunset", "sunset time"], ["city", "the forecast's town"], ["weather_channel", "weather channel name"],
  ["weather_number", "weather channel number"]];
const WHEN_LABEL = { "": "Any time", late_night: "Late night (11 PM – 5 AM)", morning: "Mornings (5 – 11 AM)", daytime: "Daytime (11 AM – 5 PM)",
  evening: "Evenings (5 – 11 PM)", weekend: "Weekends", rain: "When it's raining", snow: "When it's snowing", storm: "During thunderstorms",
  clear: "When skies are clear", cloudy: "When it's cloudy", fog: "When it's foggy", hot: "When it's hot (85°F / 29°C or more)",
  cold: "When it's cold (40°F / 4°C or less)", freezing: "When it's freezing (32°F / 0°C or less)", windy: "When it's windy (20 mph or more)",
  nice: "When it's nice out (62–80°F, clear)" };
const WHEN_SHORT = { late_night: "late night", morning: "mornings", daytime: "daytime", evening: "evenings", weekend: "weekends",
  rain: "rain", snow: "snow", storm: "storms", clear: "clear", cloudy: "cloudy", fog: "fog", hot: "hot", cold: "cold", freezing: "freezing",
  windy: "windy", nice: "nice out" };
const TIME_WHEN = ["late_night", "morning", "daytime", "evening", "weekend"];
async function renderCardImg(bumper, card) {
  const r = await fetch("/api/bumpers/render", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ bumper, card }) });
  if (!r.ok) throw new Error(await r.text());
  return URL.createObjectURL(await r.blob());
}
let bumperFilter = "all";
async function showBumpers() {
  const [list, packs, settings, aiS] = await Promise.all([api("GET", "bumpers"), api("GET", "bumpers/packs").catch(() => ({})),
    api("GET", "settings").catch(() => ({})), api("GET", "ai").catch(() => ({}))]);

  const FILTERS = [["all", "All"], ["into_break", "Into break"], ["out_of_break", "Back from break"], ["next", "Before next show"], ["any", "Anywhere"],
    ["weather", "Weather"], ["time", "Time of day"], ["ai", "AI"]];
  bumperFilter = sessionStorage.getItem("jfb-bf") || "all";
  const matchF = (f, b) => f === "all" || b.kind === f || (f === "weather" && b.weather) || (f === "time" && TIME_WHEN.includes(b.when)) || (f === "ai" && (b.ai || {}).on);
  const match = (b) => matchF(bumperFilter, b);
  const wxNote = packs.weather_bumpers ? (packs.weather_channel
    ? `<p class="sub">🌤 <span>${packs.weather_values && packs.weather_values.weather ? (packs.weather_values.city ? `Right now: ${esc(packs.weather_values.weather)} in ${esc(packs.weather_values.city)}.` : `Right now: ${esc(packs.weather_values.weather)}.`) : "Waiting for the forecast."}</span>
       <span>Weather bumpers quote your weather channel's forecast, and ones marked for rain, cold, etc. only air when that's actually happening.</span></p>`
    : `<p class="sub">🌤 ${packs.weather_bumpers} bumpers talk about the weather. They stay off the air until you add a weather channel (Channels → New → Weather channel).</p>`) : "";
  view.innerHTML = `<div class="row" style="margin-bottom:8px"><h1 style="margin:0">Bumpers</h1><span class="spacer"></span>
    ${packs.missing ? `<button class="btn" id="restore" title="Bring back built-in bumpers you deleted">Restore ${packs.missing} built-in bumper${packs.missing > 1 ? "s" : ""}</button>` : ""}
    <a class="btn primary" href="#/bumper/new">+ New bumper</a></div>
    <p class="sub" style="margin-bottom:8px">Short text cards between shows and around commercial breaks: simple words on a plain background, a beat of black between cards.
      Turn them on per channel under <b>Edit channel → Bumpers</b>. Text can include live details like <code>{show}</code>, <code>{next}</code>, <code>{time}</code> or <code>{weather}</code>.</p>
    ${wxNote}
    <div class="card aicard" style="margin:12px 0"><div class="row" style="gap:12px;flex-wrap:wrap">
      <div style="flex:1;min-width:240px"><b>✨ AI writer</b> <span class="badge ${aiS.enabled && aiS.ready ? "ok" : "off"}">${!aiS.enabled ? "Off" : aiS.ready ? "Ready" : "Needs setting up"}</span>
        <div class="sub" style="margin-top:4px">${aiS.enabled && aiS.ready ? "A small language model on this computer writes fresh words for the AI bumpers each time they air."
          : "A small language model on this computer can write fresh words for the AI bumpers each time they air: what just aired, what's next, the hour, the weather. Until it's set up, they air with their own text."}</div></div>
      <a class="btn${aiS.enabled ? "" : " primary"}" href="#/ai">${aiS.enabled ? "AI writer settings" : "Set it up"}</a></div></div>
    <div class="card" style="margin:12px 0"><div class="row" style="align-items:flex-end;gap:12px">
      <label class="f" style="flex:1">🎵 Default music for bumpers (a file or a folder on the Broadcast server; a folder plays a random track each time)
        <input type="text" id="bmusic" value="${esc(settings.bumper_music_path || "")}" placeholder="e.g. D:\\Music\\Bumper Beds"></label>
      <button class="btn" id="bmusic_save">Save</button></div>
      <div class="sub" id="bmusic_info" style="margin-top:6px">Used by every text bumper that doesn't pick its own music. With nothing set, bumpers use the channel's music, or play silent.</div>
      <div class="row${settings.music_match_loudness !== false && !+settings.music_volume_db ? " adv" : ""}" style="align-items:flex-end;gap:16px;margin-top:12px;flex-wrap:wrap">
        <label class="check" style="flex:1;min-width:260px"><input type="checkbox" id="mlevel_match" ${settings.music_match_loudness !== false ? "checked" : ""}>
          Match music to the shows' volume <span class="sub">(recommended: music is mastered much louder than TV, so each track is measured once and turned down to match)</span></label>
        <label class="f" style="min-width:260px">🔊 Music volume: <b id="mlevel_val"></b>
          <input type="range" id="mlevel" min="-30" max="10" step="1" value="${+settings.music_volume_db || 0}">
          <span class="row sub" style="justify-content:space-between"><span>quieter</span><span>louder</span></span></label></div>
      <div class="sub${settings.music_match_loudness !== false && !+settings.music_volume_db ? " adv" : ""}" style="margin-top:4px">Applies to all background music: bumpers, “Up Next” cards, the guide and the weather channel. Changes apply from the next bumper or card.</div></div>
    <div class="presets" style="margin:12px 0 16px">${FILTERS.map(([k, l]) => `<button class="btn small ${bumperFilter === k ? "primary" : ""}" data-bf="${k}">${l} <span class="sub">${list.filter((b) => matchF(k, b)).length}</span></button>`).join("")}</div>
    <div class="bgrid"></div>`;
  $$("[data-bf]").forEach((x) => {
    x.onclick = () => { bumperFilter = x.dataset.bf; sessionStorage.setItem("jfb-bf", bumperFilter); showBumpers(); }; });
  const musicInfo = async () => {
    const path = $("#bmusic").value.trim();
    if (!path) { $("#bmusic_info").textContent = "Used by every text bumper that doesn't pick its own music. With nothing set, bumpers use the channel's music, or play silent."; return; }
    try {
      const r = await api("GET", "bumpers/music_check?path=" + encodeURIComponent(path));
      $("#bmusic_info").textContent = r.kind === "folder" ? (r.files ? `✓ Folder with ${r.files >= 5000 ? "5000+" : r.files} audio file${r.files === 1 ? "" : "s"}: a random one plays under each bumper.` : "⚠ That folder has no audio files (mp3, m4a, aac, flac, ogg, opus, wav).")
        : r.kind === "file" ? (r.ok ? `✓ ${r.name} plays under every bumper.` : "⚠ That file isn't an audio type the bumpers can use.")
        : "⚠ Not found on the Broadcast server. Use a path as that computer sees it.";
      if (r.measurable && $("#mlevel_match").checked && r.measured < r.measurable) {
        $("#bmusic_info").textContent += ` Measuring volume: ${r.measured} of ${r.measurable} done (in the background; unmeasured tracks are turned down by a typical amount meanwhile).`;
        clearTimeout(musicInfo.t); musicInfo.t = setTimeout(() => { if ($("#bmusic_info")) musicInfo(); }, 5000);
      }
    } catch (e) { $("#bmusic_info").textContent = e.message; }
  };
  musicInfo();
  const mlevelText = () => {
    const v = +$("#mlevel").value;
    $("#mlevel_val").textContent = v === 0 ? ($("#mlevel_match").checked ? "matched" : "as recorded") : (v > 0 ? "+" : "") + v + " dB";
  };
  mlevelText();
  const musicDirty = () => $("#bmusic_save").classList.add("primary");
  $("#mlevel").oninput = () => { mlevelText(); musicDirty(); };
  $("#mlevel_match").onchange = () => { mlevelText(); musicDirty(); };
  $("#bmusic").addEventListener("input", musicDirty);
  $("#bmusic_save").onclick = async () => {
    try {
      await api("POST", "settings", { bumper_music_path: $("#bmusic").value.trim().replace(/^"|"$/g, ""),
        music_match_loudness: $("#mlevel_match").checked, music_volume_db: +$("#mlevel").value });
      toast("Music settings saved"); $("#bmusic_save").classList.remove("primary"); musicInfo();
    }
    catch (e) { toast(e.message, true); }
  };
  $("#bmusic").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#bmusic_save").click(); });
  if ($("#restore")) $("#restore").onclick = async () => { const r = await api("POST", "bumpers/restore"); toast(`Restored ${r.restored} bumpers`); showBumpers(); };
  const shown = list.filter(match);
  $(".bgrid").innerHTML = `${shown.map((b) => `<div class="card stack" style="gap:10px">
      <img class="bthumb" data-thumb="${b.id}" alt="">
      <b>${nm(b.name)}</b><div class="row" style="gap:6px">${(b.ai || {}).on ? '<span class="badge" data-noi18n title="AI">✨ AI</span>' : ""}${b.when ? `<span class="badge" title="${esc(WHEN_LABEL[b.when] || "")}">${TIME_WHEN.includes(b.when) ? "🕒" : "🌤"} ${esc(WHEN_SHORT[b.when] || b.when)}</span>` : b.weather ? '<span class="badge">🌤 weather</span>' : ""}<span class="badge">${esc(KIND_LABEL[b.kind])}</span><span class="spacer"></span><span class="sub">${b.duration.toFixed(1)}s</span></div>
      <div class="sub">${b.cards.map((c) => esc(c.text)).join(" / ")}</div>
      <div class="row"><a class="btn small" href="#/bumper/${b.id}">Edit</a><button class="btn small danger" data-del="${b.id}">Delete</button></div>
    </div>`).join("") || '<div class="empty">No bumpers here.</div>'}`;
  for (const b of shown) {
    const img = $(`[data-thumb="${b.id}"]`);
    const idx = Math.min(b.cards.length - 1, b.cards.length > 1 ? 1 : 0);
    renderCardImg(b, idx).then((u) => (img.src = u)).catch(() => { });
  }
  $$("[data-del]").forEach((x) => (x.onclick = async () => {
    if (!confirm("Delete this bumper?")) return;
    await api("DELETE", "bumpers/" + x.dataset.del); route();
loadStatus();
  }));
}

// --------------------------------------------------------------------------- the AI writer
// A small language model that writes the bumpers marked "written by AI" (jfbroadcast/ai.py). This page sets it up:
// how the model runs, which model, what it's told, how adventurous it is, a test run, and the log of what it wrote.
const AI_TEMPS = [[0.3, "Careful"], [0.6, "Steady"], [0.9, "Lively"], [1.2, "Loose"], [1.5, "Wild"]];
const aiTempName = (v) => AI_TEMPS.reduce((best, x) => (Math.abs(x[0] - v) < Math.abs(best[0] - v) ? x : best))[1];
const aiSize = (n) => (n >= 1e9 ? (n / 1e9).toFixed(n >= 1e10 ? 0 : 1) + " GB" : Math.max(1, Math.round(n / 1e6)) + " MB");
const aiWhen = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

async function showAi() {
  const T_ = (x, ...v) => (window.t ? window.t(x, ...v) : x.replace(/\{(\d)\}/g, (m, i) => v[+i]));
  let [S, s, chans, bumpers] = await Promise.all([api("GET", "ai"), api("GET", "settings"), api("GET", "channels"), api("GET", "bumpers")]);
  chans = (Array.isArray(chans) ? chans : chans.channels || []).filter((c) => !["guide", "weather", "pictures"].includes(c.type));
  const aiB = bumpers.filter((b) => (b.ai || {}).on);
  let mode = s.ai_mode === "server" ? "server" : "builtin", dirty = false;
  const defs = { ai_gpu: false, ai_threads: 0, ai_keep_minutes: 10, ai_block: "", ai_server_key: "" };
  const AV = (...k) => (k.every((x) => (s[x] ?? defs[x]) === defs[x]) ? " adv" : "");
  view.innerHTML = `<div class="row" style="margin-bottom:12px"><a href="#/bumpers" class="btn small">← Bumpers</a>
      <h1 style="margin:0">✨ AI writer</h1><span class="badge" id="ai_pill" data-noi18n></span><span class="spacer"></span>
      <button class="btn primary" id="ai_save">Save</button></div>
    <p class="sub" style="margin:0 0 12px">A small language model that runs on this computer and writes fresh words for the AI bumpers, using what the channel knows: what just aired, what's next, the day, the hour, the weather. Each one is written a few minutes before it airs and checked; if it isn't ready or doesn't pass, the bumper's own text airs instead.</p>
    <div class="stack">
      <div class="card"><label class="check"><input type="checkbox" id="ai_on" ${s.ai_enabled ? "checked" : ""}> <b>Let the AI writer write the AI bumpers</b></label>
        <p class="sub" id="ai_state" style="margin:8px 0 0"></p></div>
      <div class="card"><h2>How the model runs</h2>
        <div class="seg" id="ai_mode"><button type="button" data-v="builtin">Built in (Bumperline runs it)</button><button type="button" data-v="server">Another program (Ollama, LM Studio…)</button></div>
        <div id="ai_builtin" style="margin-top:14px">
          <h3>The runner</h3>
          <p class="sub" style="margin-top:0">A small open-source program called llama.cpp, downloaded from its makers on GitHub and checked before it's used. It only listens on this computer, and only runs while there's writing to do.</p>
          <div class="row" style="gap:10px;flex-wrap:wrap"><span id="ai_runner"></span><button class="btn small" type="button" id="ai_install"></button></div>
          <div class="progress" id="ai_iprog" style="display:none;margin-top:8px"><div></div></div>
          <label class="check${AV("ai_gpu")}" style="margin-top:10px"><input type="checkbox" id="ai_gpu" ${s.ai_gpu ? "checked" : ""}> <span>Use the graphics card</span> <span class="sub">The Vulkan build: faster, but it shares the card with the video encoder. Install the runner again after changing this.</span></label>
          <h3 style="margin-top:16px">The model</h3>
          <div id="ai_models"></div>
          <div id="ai_catalog" style="margin-top:10px"></div>
          <div class="progress" id="ai_dprog" style="display:none;margin-top:8px"><div></div></div>
          <p class="sub" id="ai_dnote"></p>
          <div class="adv" data-advn="1"><h3>Your own model</h3>
            <p class="sub" style="margin-top:0">Any model in GGUF form works. Small ones (around two billion parameters or fewer) suit this job and most computers; bigger ones write better and need more memory. Paste a link to a .gguf file (on Hugging Face, the file's own link), or copy the file into the models folder and reload this page.</p>
            <p class="sub" data-noi18n><code id="ai_folder"></code></p>
            <div class="row" style="gap:6px;flex-wrap:nowrap"><input type="text" id="ai_url" style="flex:1" spellcheck="false" placeholder="https://huggingface.co/…/resolve/main/model-Q4_K_M.gguf"><button class="btn small" type="button" id="ai_addurl">Download</button></div></div>
          <div class="form adv" data-advn="2" style="margin-top:12px">
            <label class="f${AV("ai_threads")}">Processor threads (0 = chosen for you)<input type="number" id="ai_threads" min="0" max="64" value="${+s.ai_threads || 0}"></label>
            <label class="f${AV("ai_keep_minutes")}">Minutes the model stays in memory after its last use<input type="number" id="ai_keep" min="1" max="720" value="${+s.ai_keep_minutes || 10}"></label></div>
        </div>
        <div id="ai_server" style="margin-top:14px">
          <p class="sub" style="margin-top:0">For a model you already run yourself. Anything that speaks the OpenAI chat API works: Ollama, LM Studio, or a llama.cpp server. Give the address as this Bumperline computer sees it.</p>
          <p class="sub" data-noi18n>Ollama: <code>http://localhost:11434</code> · LM Studio: <code>http://localhost:1234</code></p>
          <div class="form">
            <label class="f">Address<input type="text" id="ai_surl" spellcheck="false" value="${esc(s.ai_server_url || "")}" placeholder="http://localhost:11434"></label>
            <label class="f">Model<span class="row" style="gap:6px;flex-wrap:nowrap"><input type="text" id="ai_smodel" list="ai_smodels" spellcheck="false" value="${esc(s.ai_server_model || "")}" placeholder="the first one it offers" style="flex:1"><button class="btn small" type="button" id="ai_find">Find models</button></span><datalist id="ai_smodels"></datalist></label>
            <label class="f${AV("ai_server_key")}">Key (only if the server asks for one)<input type="password" id="ai_skey" autocomplete="off" value="${esc(s.ai_server_key || "")}"></label></div>
          <p class="sub" id="ai_snote"></p></div>
      </div>
      <div class="card"><h2>What it's told</h2>
        <label class="f"><span>Its job and its voice</span> <span class="sub">This is the base prompt: every AI bumper starts from it. The facts for the moment and the format of the answer are added for you.</span>
          <textarea id="ai_prompt" rows="7" spellcheck="true" data-noi18n>${esc(s.ai_prompt || S.default_prompt)}</textarea></label>
        <div class="row" style="margin-top:6px"><button class="btn small" type="button" id="ai_preset">Back to the built-in prompt</button><span class="sub" id="ai_pnote"></span></div>
        <label class="f" style="margin-top:14px"><span><span>Temperature</span>: <b id="ai_temp_v" data-noi18n></b></span>
          <input type="range" id="ai_temp" min="0.1" max="1.6" step="0.05" value="${+s.ai_temperature || 0.9}">
          <span class="row sub" style="justify-content:space-between"><span>careful, more alike</span><span>adventurous, more surprises</span></span></label>
        <p class="sub">Higher is funnier and stranger, and goes wrong more often (more bumpers fall back to their own text). A bumper can have its own temperature.</p>
        <label class="f${AV("ai_block")}" style="margin-top:10px"><span>Words and phrases that must never appear</span> <span class="sub">One per line. A bumper that uses one isn't shown.</span>
          <textarea id="ai_block" rows="3" spellcheck="false">${esc(s.ai_block || "")}</textarea></label></div>
      <div class="card"><h2>Try it</h2>
        <p class="sub" style="margin-top:0">Writes one bumper now, with the prompt and temperature on this page (saved or not), as if it were airing on the channel you pick. How the model runs has to be saved first.</p>
        <div class="form">
          <label class="f">Channel<select id="ai_tch">${chans.map((c) => `<option value="${c.id}" data-noi18n>${esc(c.number + "  " + c.name)}</option>`).join("") || '<option value="">(a sample channel)</option>'}</select></label>
          <label class="f">Bumper<select id="ai_tb">${aiB.map((b) => `<option value="${b.id}" data-noi18n>${esc(b.name)}</option>`).join("")}<option value="">A simple station ident</option></select></label></div>
        <div class="row" style="margin-top:10px"><button class="btn" type="button" id="ai_try">✨ Write one</button><span class="sub" id="ai_tnote"></span></div>
        <div id="ai_tout" style="display:none;margin-top:12px"><div class="aiout" id="ai_tlines" data-noi18n></div>
          <details style="margin-top:8px"><summary class="sub">What the model was told, and what it answered</summary><pre class="aipre" id="ai_tasked" data-noi18n></pre></details></div></div>
      <div class="card"><div class="row"><h2 style="margin:0">What it has written</h2><span class="spacer"></span><button class="btn small" type="button" id="ai_logre">Refresh</button><button class="btn small danger" type="button" id="ai_logclr">Clear</button></div>
        <div id="ai_log" style="margin-top:10px"></div></div>
    </div>`;
  $("#ai_folder").textContent = S.models_folder;
  const mark = () => { dirty = true; $("#ai_save").classList.add("dirty"); };
  const modeDraw = () => {
    $("#ai_mode").querySelectorAll("button").forEach((b) => { b.classList.toggle("on", b.dataset.v === mode); b.setAttribute("aria-pressed", String(b.dataset.v === mode)); });
    $("#ai_builtin").style.display = mode === "builtin" ? "" : "none";
    $("#ai_server").style.display = mode === "server" ? "" : "none";
  };
  const tempDraw = () => { const v = +$("#ai_temp").value; $("#ai_temp_v").textContent = `${v.toFixed(2)} · ${T_(aiTempName(v))}`; };
  const draw = () => {
    const on = $("#ai_on").checked, run = S.install || {}, dl = S.download || {};
    const pill = $("#ai_pill");
    pill.textContent = !S.enabled ? T_("Off") : S.ready ? T_("Ready") : T_("Needs setting up");
    pill.className = "badge" + (S.enabled && S.ready ? " ok" : " off");
    $("#ai_state").textContent = S.problem && S.mode === mode ? T_(S.problem) + " " + T_("Until then, AI bumpers air with their own text.")
      : !on ? T_("Off: AI bumpers air with their own text, like any other bumper.")
      : S.last_error ? T_("Last problem: {0}", S.last_error)
      : S.running ? T_("The model is loaded ({0}).", S.loaded_model) : T_("Ready. The model loads when a channel with AI bumpers is being watched.");
    // the runner
    $("#ai_runner").textContent = S.runner ? T_("Installed: llama.cpp {0}", S.runner.tag || S.runner.version) + (S.runner.gpu ? " · Vulkan" : "") : S.can_install ? T_("Not installed yet.") : T_("There's no ready-made runner for this kind of computer: use “Another program” instead.");
    $("#ai_install").textContent = T_(run.running ? "Installing…" : S.runner ? "Get the newest" : "Install the runner");
    $("#ai_install").disabled = !!run.running || !S.can_install;
    $("#ai_install").classList.toggle("primary", !S.runner && !run.running);
    $("#ai_iprog").style.display = run.running ? "" : "none";
    if (run.running) $("#ai_iprog").firstElementChild.style.width = (run.total ? Math.round(100 * run.done / run.total) : 5) + "%";
    if (run.error) $("#ai_runner").textContent = "⚠ " + T_(run.error);
    else if (run.running) $("#ai_runner").textContent = T_(run.phase || "Installing…");
    // the models here, and the ones on offer
    const cur = (S.models.find((m) => m.current) || {}).file;
    $("#ai_models").innerHTML = S.models.length ? S.models.map((m) => `<label class="check aimodel"><input type="radio" name="ai_model" value="${esc(m.file)}" ${m.file === cur ? "checked" : ""}>
        <span data-noi18n><b>${esc(m.file)}</b> <span class="sub">${aiSize(m.size)}</span></span><span class="spacer"></span>
        <button class="btn small danger" type="button" data-aidel="${esc(m.file)}">Delete</button></label>`).join("")
      : `<p class="sub" style="margin:0">${T_("No model yet. Download one of these to start:")}</p>`;
    $("#ai_catalog").innerHTML = S.catalog.filter((c) => !c.installed).map((c) => `<div class="aicat"><div><b data-noi18n>${esc(c.name)}</b> <span class="sub" data-noi18n>${aiSize(c.size)} · ${esc(c.license)}</span>
        <div class="sub" data-noi18n>${esc(T_(c.note))} ${esc(T_("Needs about {0} GB of free memory.", c.ram_gb))}</div></div>
        <button class="btn small${S.models.length ? "" : " primary"}" type="button" data-aiget="${c.id}" ${dl.running ? "disabled" : ""}>Download</button></div>`).join("");
    $("#ai_dprog").style.display = dl.running ? "" : "none";
    if (dl.running) $("#ai_dprog").firstElementChild.style.width = (dl.total ? Math.round(100 * dl.done / dl.total) : 3) + "%";
    $("#ai_dnote").innerHTML = dl.running ? `${T_("Downloading {0}: {1} of {2}", esc(dl.name), aiSize(dl.done), dl.total ? aiSize(dl.total) : "?")} <button class="btn small" type="button" id="ai_dcancel">Cancel</button>`
      : dl.error ? "⚠ " + esc(T_(dl.error)) : "";
    if ($("#ai_dcancel")) $("#ai_dcancel").onclick = async () => { await api("POST", "ai/models/cancel"); };
    $$("[name=ai_model]").forEach((x) => (x.onchange = mark));
    $$("[data-aidel]").forEach((x) => (x.onclick = async () => {
      if (!confirm(T_("Delete this model file from the server?"))) return;
      try { await api("DELETE", "ai/models/" + encodeURIComponent(x.dataset.aidel)); await reload(); } catch (e) { toast(e.message, true); }
    }));
    $$("[data-aiget]").forEach((x) => (x.onclick = async () => {
      try { await api("POST", "ai/models/download", { id: x.dataset.aiget }); await reload(); poll(); } catch (e) { toast(e.message, true); }
    }));
    advCards();
  };
  const reload = async () => { S = await api("GET", "ai"); if ($("#ai_pill")) draw(); };
  const poll = () => {
    clearInterval(timer);
    timer = setInterval(async () => {
      if (!$("#ai_pill")) return clearInterval(timer);
      const was = (S.install || {}).running || (S.download || {}).running;
      await reload();
      if (!((S.install || {}).running || (S.download || {}).running)) { clearInterval(timer); if (was) toast(T_((S.install || {}).error || (S.download || {}).error ? "That didn't work: see the note on the page" : "Done"), !!((S.install || {}).error || (S.download || {}).error)); }
    }, 1500);
  };
  const collect = () => ({ ai_enabled: $("#ai_on").checked, ai_mode: mode, ai_gpu: $("#ai_gpu").checked,
    ai_model: ($("[name=ai_model]:checked") || {}).value || s.ai_model || "", ai_threads: Math.max(0, +$("#ai_threads").value || 0),
    ai_keep_minutes: Math.max(1, +$("#ai_keep").value || 10), ai_server_url: $("#ai_surl").value.trim(), ai_server_model: $("#ai_smodel").value.trim(),
    ai_server_key: $("#ai_skey").value, ai_temperature: +$("#ai_temp").value,
    ai_prompt: $("#ai_prompt").value.trim() === S.default_prompt.trim() ? "" : $("#ai_prompt").value.trim(), ai_block: $("#ai_block").value.trim() });
  const save = async (quiet) => {
    try {
      s = await api("POST", "settings", collect()); dirty = false; $("#ai_save").classList.remove("dirty");
      await reload(); if (!quiet) toast("Saved"); loadStatus();
      return true;
    } catch (e) { toast(e.message, true); return false; }
  };
  $("#ai_save").onclick = () => save();
  $("#ai_mode").querySelectorAll("button").forEach((b) => (b.onclick = () => { mode = b.dataset.v; modeDraw(); mark(); draw(); }));
  ["ai_on", "ai_gpu", "ai_threads", "ai_keep", "ai_surl", "ai_smodel", "ai_skey", "ai_prompt", "ai_block"].forEach((k) => $("#" + k).addEventListener("input", mark));
  $("#ai_on").addEventListener("change", draw);
  $("#ai_temp").oninput = () => { tempDraw(); mark(); };
  $("#ai_preset").onclick = () => { $("#ai_prompt").value = S.default_prompt; mark(); $("#ai_pnote").textContent = T_("The built-in prompt is back. Save to keep it."); };
  $("#ai_install").onclick = async () => {
    try { await api("POST", "ai/install", { gpu: $("#ai_gpu").checked }); await reload(); poll(); } catch (e) { toast(e.message, true); }
  };
  $("#ai_addurl").onclick = async () => {
    try { await api("POST", "ai/models/download", { url: $("#ai_url").value.trim() }); $("#ai_url").value = ""; await reload(); poll(); } catch (e) { toast(e.message, true); }
  };
  $("#ai_find").onclick = async () => {
    $("#ai_snote").textContent = T_("Asking the server…");
    try {
      const r = await api("POST", "ai/server_models", { url: $("#ai_surl").value.trim(), key: $("#ai_skey").value });
      $("#ai_smodels").innerHTML = r.models.map((m) => `<option value="${esc(m)}">`).join("");
      $("#ai_snote").textContent = r.models.length ? T_("It answered. Models there: {0}", r.models.slice(0, 12).join(", ")) : T_("It answered, but it has no models yet. Add one there first.");
      if (r.models.length && !$("#ai_smodel").value) { $("#ai_smodel").value = r.models[0]; mark(); }
    } catch (e) { $("#ai_snote").textContent = "⚠ " + e.message; }
  };
  $("#ai_try").onclick = async () => {
    const b = bumpers.find((x) => x.id === $("#ai_tb").value);
    $("#ai_try").disabled = true; $("#ai_tnote").textContent = T_("Writing… (the first one takes longer while the model loads)");
    try {
      const r = await api("POST", "ai/write", { channel: $("#ai_tch").value, bumper: b || undefined, temperature: +$("#ai_temp").value, prompt: collect().ai_prompt });
      $("#ai_tout").style.display = "";
      $("#ai_tlines").innerHTML = r.ok ? r.lines.map((l) => `<div>${esc(l)}</div>`).join("") : `<div class="sub">⚠ ${esc(T_("Not usable: {0}. On air, the bumper's own text would have aired instead.", T_(r.why)))}</div>`;
      $("#ai_tasked").textContent = r.asked + "\n\n──────── " + r.model + " · " + (r.ms / 1000).toFixed(1) + " s\n" + (r.raw || "(nothing)");
      $("#ai_tnote").textContent = T_("{0} seconds", (r.ms / 1000).toFixed(1));
    } catch (e) { $("#ai_tnote").textContent = "⚠ " + e.message; }
    $("#ai_try").disabled = false; reload(); drawLog();
  };
  const drawLog = async () => {
    let L = [];
    try { L = await api("GET", "ai/log"); } catch (e) { /* shown empty */ }
    if (!$("#ai_log")) return;
    $("#ai_log").innerHTML = L.length ? `<div class="ailog">${L.slice(0, 60).map((e) => {
      const st = e.purpose === "test" ? ["Test", ""] : e.aired ? ["Aired", "ok"] : !e.ok ? ["Not used", "off"] : e.for * 1000 > Date.now() ? ["Waiting to air", ""] : ["Not aired", "off"];
      return `<div class="airow"><span class="sub" data-noi18n>${aiWhen(e.t)}</span><span class="badge ${st[1]}">${st[0]}</span>
        <span data-noi18n><b>${esc(e.bumper)}</b> <span class="sub">${esc(e.channel || "")}</span><br>${e.ok ? esc(e.lines.join(" / ")) : `<span class="sub">${esc(T_(e.why))}${e.raw ? " — “" + esc(e.raw.replace(/\s*\n\s*/g, " / ").slice(0, 160)) + "”" : ""}${e.near ? " ≈ “" + esc(e.near.slice(0, 160)) + "”" : ""}</span>`}</span></div>`;
    }).join("")}</div>` : `<p class="sub" style="margin:0">${T_("Nothing yet. What the model writes for the air, and each test, is listed here.")}</p>`;
  };
  $("#ai_logre").onclick = drawLog;
  $("#ai_logclr").onclick = async () => { if (!confirm(T_("Clear the list?"))) return; await api("DELETE", "ai/log"); drawLog(); };
  leaveGuard = (silent) => !(dirty && (silent || !confirm("Leave without saving?")));
  modeDraw(); tempDraw(); draw(); drawLog();
  if ((S.install || {}).running || (S.download || {}).running) poll();
}

async function showBumper(id) {
  let b;
  await Promise.all([loadThemes(), loadDefs()]);
  if (id === "new") b = { name: "New bumper", kind: "any", gap: 0.35, music_path: "", cards: [{ text: "you're watching {channel}.", seconds: 3 }],
    style: { bg: "#000000", fg: "#ffffff", font: "regular", size: "medium", align: "center", case: "lower", tag: "[{channel}]", tag_pos: "bottom-right", font_path: "", font_id: "" } };
  else b = (await api("GET", "bumpers")).find((x) => x.id === id);
  if (!b) { view.innerHTML = '<div class="card">Bumper not found.</div>'; return; }
  let sel = 0, playing = null;
  const st = b.style;
  const BS = (...keys) => advAt(st, DEFS.bumper_style, keys);
  const ai = b.ai || {}, aiS = await api("GET", "ai").catch(() => ({}));
  const defMusic = ((await api("GET", "settings").catch(() => ({}))).bumper_music_path || "");
  view.innerHTML = `<div class="row" style="margin-bottom:16px"><a href="#/bumpers" class="btn small">← Bumpers</a>
      <h1 style="margin:0">${id === "new" ? "New bumper" : nm(b.name)}</h1><span class="spacer"></span><button class="btn primary" id="save">Save</button></div>
    <div class="editor"><div class="stack">
      <div class="card"><div class="form">
        <label class="f">Name<input type="text" id="b_name" value="${esc(b.name)}"></label>
        <label class="f">Where it plays<select id="b_kind">${Object.entries(KIND_LABEL).map(([k, l]) => `<option value="${k}" ${b.kind === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f wide">When it plays<select id="b_when">
          <option value="">${WHEN_LABEL[""]}</option>
          <optgroup label="Time of day">${TIME_WHEN.map((k) => `<option value="${k}" ${b.when === k ? "selected" : ""}>${WHEN_LABEL[k]}</option>`).join("")}</optgroup>
          <optgroup label="Weather (from your weather channel)">${Object.keys(WHEN_SHORT).filter((k) => !TIME_WHEN.includes(k)).map((k) => `<option value="${k}" ${b.when === k ? "selected" : ""}>${WHEN_LABEL[k]}</option>`).join("")}</optgroup></select></label>
      </div></div>
      <div class="card aicard"><h2>✨ AI writer</h2>
        <label class="check"><input type="checkbox" id="b_ai" ${ai.on ? "checked" : ""}> Let the AI writer rewrite this bumper each time it airs</label>
        <div id="b_aibox" style="margin-top:10px">
          <label class="f"><span>What should it say?</span> <span class="sub">In your own words: what the bumper is for, and any tone you want.</span>
            <textarea id="b_ask" rows="3" maxlength="800" placeholder="${esc(aiS.default_ask || "")}">${esc(ai.ask || "")}</textarea></label>
          <div class="form" style="margin-top:10px">
            <label class="f">How many lines<select id="b_ailm"><option value="">One per card</option><option value="range" ${ai.lines ? "selected" : ""}>A different number each time</option></select></label></div>
          <div class="form ailines" id="b_ailr">
            <label class="f"><span>Fewest: <b id="b_ailov" data-noi18n></b></span><input type="range" id="b_ailo" min="1" max="6" step="1" value="${ai.lines ? ai.lines[0] : 2}"></label>
            <label class="f"><span>Most: <b id="b_aihv" data-noi18n></b></span><input type="range" id="b_aihi" min="1" max="6" step="1" value="${ai.lines ? ai.lines[1] : 6}"></label></div>
          <p class="sub" id="b_ailnote" style="margin:4px 0 0" data-noi18n></p>
          <div class="form${ai.temp == null ? " adv" : ""}" style="margin-top:10px">
            <label class="f">Temperature<select id="b_aitm"><option value="">The station's setting</option><option value="own" ${ai.temp != null ? "selected" : ""}>Its own…</option></select></label>
            <label class="f" id="b_aitl"><span><b id="b_aitv" data-noi18n></b></span><input type="range" id="b_ait" min="0.1" max="1.6" step="0.05" value="${ai.temp != null ? ai.temp : 0.9}"></label></div>
          <p class="sub" id="b_ainote" style="margin-bottom:6px"></p>
          <div class="row"><button class="btn small" type="button" id="b_aitry">✨ Try it</button><span class="sub" id="b_aitnote" data-noi18n></span></div>
          <div class="aiout" id="b_aiout" style="display:none;margin-top:10px" data-noi18n></div>
          <p class="sub" style="margin-bottom:0">The cards below are this bumper's own text. They set how long each line stays up, and they air whenever the AI's words aren't ready or don't pass the checks.</p></div></div>
      <div class="card"><h2>Cards</h2><div id="cards"></div>
        <div class="row" style="margin-top:8px"><button class="btn small" id="addcard">+ Add card</button><span class="spacer"></span>
          <label class="f${+b.gap === 0.35 ? " adv" : ""}" style="flex-direction:row;align-items:center;gap:8px">Black between cards (s)<input type="number" id="b_gap" min="0" max="3" step="0.05" value="${b.gap}" style="width:80px"></label></div>
        <div class="vars sub" style="margin-top:10px">Insert: ${VARS.map(([v, d]) => `<code data-var="${v}" title="${d}">{${v}}</code>`).join("")}</div>
        <div class="vars sub${WX_VARS.some(([v]) => JSON.stringify(b.cards).includes("{" + v)) ? "" : " adv"}" style="margin-top:6px">Weather: ${WX_VARS.map(([v, d]) => `<code data-var="${v}" title="${d}">{${v}}</code>`).join("")}
          <br><span>Weather words come from your weather channel. A bumper that uses them is skipped when there's no forecast.</span></div></div>
      <div class="card${BS("font_id", "font_path")}"><h2>Font</h2><input type="hidden" id="s_fontid" value="${esc(st.font_id || "")}">
        <div class="fontgrid" id="fontgrid"></div>
        <p class="sub">Your own .ttf/.otf files show up here after you drop them in the fonts folder (see Appearance). Or point to any font file under Look.</p></div>
      <div class="card"><h2>Look</h2><div class="form">
        <label class="f">Background<input type="color" id="s_bg" value="${esc(st.bg)}"></label>
        <label class="f">Text<input type="color" id="s_fg" value="${esc(st.fg)}"></label>
        <label class="f${BS("font")}">Weight<select id="s_font"><option value="regular">Regular</option><option value="bold" ${st.font === "bold" ? "selected" : ""}>Bold</option></select></label>
        <label class="f${BS("size")}">Size<select id="s_size">${["small", "medium", "large", "huge"].map((x) => `<option ${st.size === x ? "selected" : ""}>${x}</option>`).join("")}</select></label>
        <label class="f${BS("align")}">Alignment<select id="s_align"><option value="center">Centered</option><option value="left" ${st.align === "left" ? "selected" : ""}>Left</option></select></label>
        <label class="f${BS("case")}">Letter case<select id="s_case"><option value="lower">all lowercase</option><option value="asis" ${st.case === "asis" ? "selected" : ""}>As typed</option><option value="upper" ${st.case === "upper" ? "selected" : ""}>ALL CAPS</option></select></label>
        <label class="f${BS("tag", "tag_pos")}">Corner tag<input type="text" id="s_tag" value="${esc(st.tag)}" placeholder="[{channel}]"></label>
        <label class="f${BS("tag", "tag_pos")}">Tag corner<select id="s_tagpos">${["bottom-right", "bottom-left", "top-right", "top-left"].map((x) => `<option ${st.tag_pos === x ? "selected" : ""}>${x}</option>`).join("")}</select></label>
        <label class="f wide${BS("font_path")}">Or a font file (any .ttf/.otf on the Broadcast server — overrides the font above)<input type="text" id="s_fontpath" value="${esc(st.font_path || "")}" placeholder="auto"></label>
        <label class="f wide">Music (file or folder on the Broadcast server, optional)<input type="text" id="b_music" value="${esc(b.music_path || "")}"
          placeholder="${defMusic ? "default: " + esc(defMusic) : "default: the channel's music, or silence"}">
          <span class="sub">${defMusic ? `Leave empty to use the default bumper music (<a href="#/bumpers">change</a>).` : `Leave empty to use the channel's music. Set a default for all bumpers on the <a href="#/bumpers">Bumpers page</a>.`}</span></label>
      </div></div>
    </div><div class="stack"><div class="card"><h2>Preview</h2>
      <div class="preview"><img id="pimg" alt=""></div>
      <div class="row" style="margin-top:10px"><button class="btn small" id="play">▶ Play</button><span class="sub" id="pinfo"></span></div>
      <p class="sub">Sample values: show “Cosmic Diner”, next “Midnight Mysteries”; weather is live when your weather channel has a forecast. On air, the real titles are filled in.</p></div></div></div>`;

  const collect = () => ({ id: id === "new" ? undefined : b.id, name: $("#b_name").value.trim() || "Bumper", kind: $("#b_kind").value,
    when: $("#b_when").value, pack: b.pack,
    ai: { on: $("#b_ai").checked, ask: $("#b_ask").value.trim(), temp: $("#b_aitm").value === "own" ? +$("#b_ait").value : null,
      ...($("#b_ailm").value === "range" ? { lines: [+$("#b_ailo").value, +$("#b_aihi").value] } : {}) },
    gap: +$("#b_gap").value || 0, music_path: $("#b_music").value.trim(), cards: b.cards,
    style: { bg: $("#s_bg").value, fg: $("#s_fg").value, font: $("#s_font").value, size: $("#s_size").value, align: $("#s_align").value,
      case: $("#s_case").value, tag: $("#s_tag").value, tag_pos: $("#s_tagpos").value, font_path: $("#s_fontpath").value.trim(), font_id: $("#s_fontid").value } });
  const aiSync = () => {
    $("#b_aibox").style.display = $("#b_ai").checked ? "" : "none";
    $("#b_aitl").style.display = $("#b_aitm").value === "own" ? "" : "none";
    const v = +$("#b_ait").value; $("#b_aitv").textContent = `${v.toFixed(2)} · ${window.t ? window.t(aiTempName(v)) : aiTempName(v)}`;
    const ranged = $("#b_ailm").value === "range", lo = +$("#b_ailo").value, hi = +$("#b_aihi").value;
    $("#b_ailr").style.display = ranged ? "" : "none";
    $("#b_ailov").textContent = lo; $("#b_aihv").textContent = hi;
    const nc = Math.max(1, Math.min(6, b.cards.length)), avg = b.cards.reduce((a, c) => a + (+c.seconds || 3), 0) / (b.cards.length || 1);
    const per = Math.max(2, Math.min(5, avg)), gap = +$("#b_gap").value || 0, dur = (n) => Math.round(n * per + gap * (n + 1));
    const TL = (x, ...a) => (window.t ? window.t(x, ...a) : x.replace(/\{(\d)\}/g, (m, i) => a[+i]));
    $("#b_ailnote").textContent = !ranged ? (nc === 1 ? TL("It writes one line, for the card below.") : TL("It writes {0} lines, one for each card below.", nc))
      : lo === hi ? (lo === 1 ? TL("It writes one line every time, about {0} seconds on air.", dur(1)) : TL("It writes {0} lines every time, about {1} seconds on air.", lo, dur(lo)))
      : TL("Each airing picks a number from {0} to {1}, never the same as the time before. Each line stays up about {2} seconds, so it runs {3} to {4} seconds.", lo, hi, (Math.round(per * 10) / 10).toLocaleString(document.documentElement.lang || undefined), dur(lo), dur(hi));
    $("#b_ainote").innerHTML = aiS.enabled && aiS.ready ? "" : (window.t ? window.t('The AI writer isn\'t set up yet, so this bumper airs with its own text for now. <a href="#/ai">Set it up</a>') : 'The AI writer isn\'t set up yet, so this bumper airs with its own text for now. <a href="#/ai">Set it up</a>');
  };
  ["b_ai", "b_aitm", "b_ait", "b_ailm", "b_gap"].forEach((k) => $("#" + k).addEventListener("input", aiSync));
  $("#b_ailo").addEventListener("input", () => { if (+$("#b_ailo").value > +$("#b_aihi").value) $("#b_aihi").value = $("#b_ailo").value; aiSync(); });
  $("#b_aihi").addEventListener("input", () => { if (+$("#b_aihi").value < +$("#b_ailo").value) $("#b_ailo").value = $("#b_aihi").value; aiSync(); });
  aiSync();
  $("#b_aitry").onclick = async () => {
    const T_ = (x, ...v) => (window.t ? window.t(x, ...v) : x.replace(/\{(\d)\}/g, (m, i) => v[+i]));
    $("#b_aitry").disabled = true; $("#b_aitnote").textContent = T_("Writing… (the first one takes longer while the model loads)");
    try {
      const r = await api("POST", "ai/write", { bumper: collect() });
      $("#b_aiout").style.display = "";
      $("#b_aiout").innerHTML = r.ok ? r.lines.map((l) => `<div>${esc(l)}</div>`).join("") : `<div class="sub">⚠ ${esc(T_("Not usable: {0}. On air, the bumper's own text would have aired instead.", T_(r.why)))}</div>`;
      $("#b_aitnote").textContent = T_("{0} seconds", (r.ms / 1000).toFixed(1)) + (r.ok ? " · " + (r.lines.length === 1 ? T_("1 line") : T_("{0} lines", r.lines.length)) : "");
    } catch (e) { $("#b_aitnote").textContent = "⚠ " + e.message; }
    $("#b_aitry").disabled = false;
  };
  let deb;
  const preview = () => { aiSync(); clearTimeout(deb); deb = setTimeout(async () => {
    try { $("#pimg").src = await renderCardImg(collect(), sel); } catch (e) { toast(e.message, true); }
    const total = b.cards.reduce((a, c) => a + (+c.seconds || 0), 0) + (+$("#b_gap").value || 0) * (b.cards.length + 1);
    $("#pinfo").textContent = `Card ${sel + 1} of ${b.cards.length} · total ${total.toFixed(1)}s`;
  }, 250); };
  const drawCards = () => {
    $("#cards").innerHTML = b.cards.map((c, i) => `<div class="cardrow ${i === sel ? "sel" : ""}" data-i="${i}">
      <div class="n">${i + 1}</div><textarea data-t="${i}" rows="2">${esc(c.text)}</textarea>
      <input type="number" data-s="${i}" min="0.5" max="30" step="0.5" value="${c.seconds}" title="seconds on screen">
      <div class="tools"><button class="btn small" data-up="${i}" title="Move up">↑</button><button class="btn small" data-rm="${i}" title="Remove">×</button></div></div>`).join("");
    $$("[data-t]").forEach((t) => {
      t.oninput = () => { b.cards[+t.dataset.t].text = t.value; preview(); };
      t.onfocus = () => { sel = +t.dataset.t; $$(".cardrow").forEach((r) => r.classList.toggle("sel", +r.dataset.i === sel)); preview(); };
    });
    $$("[data-s]").forEach((t) => (t.oninput = () => { b.cards[+t.dataset.s].seconds = +t.value || 3; preview(); }));
    $$("[data-rm]").forEach((x) => (x.onclick = () => { if (b.cards.length > 1) { b.cards.splice(+x.dataset.rm, 1); sel = Math.min(sel, b.cards.length - 1); drawCards(); preview(); } }));
    $$("[data-up]").forEach((x) => (x.onclick = () => { const i = +x.dataset.up; if (i > 0) { [b.cards[i - 1], b.cards[i]] = [b.cards[i], b.cards[i - 1]]; sel = i - 1; drawCards(); preview(); } }));
  };
  let lastFocus = null;
  document.addEventListener("focusin", (e) => { if (e.target.matches?.("[data-t], #s_tag")) lastFocus = e.target; });
  $$("[data-var]").forEach((c) => (c.onclick = () => {
    const t = lastFocus || $(`[data-t="${sel}"]`); if (!t) return;
    const v = `{${c.dataset.var}}`, p = t.selectionStart ?? t.value.length;
    t.value = t.value.slice(0, p) + v + t.value.slice(t.selectionEnd ?? p); t.dispatchEvent(new Event("input")); t.focus();
  }));
  $("#addcard").onclick = () => { b.cards.push({ text: "", seconds: 3 }); sel = b.cards.length - 1; drawCards(); preview(); $(`[data-t="${sel}"]`).focus(); };
  const drawFonts = () => {
    const cur = $("#s_fontid").value, bg = $("#s_bg").value, fg = $("#s_fg").value;
    const fonts = [{ id: "", name: "System font", css: "system-ui, sans-serif" }].concat((THEMES?.fonts || []).filter((f) => f.kind !== "clock" && f.id !== "system"));
    const caseOf = (t) => $("#s_case").value === "upper" ? t.toUpperCase() : $("#s_case").value === "lower" ? t.toLowerCase() : t;
    $("#fontgrid").innerHTML = fonts.map((f) => `<button type="button" class="fontpick ${cur === f.id ? "on" : ""}" data-font="${esc(f.id)}" title="${esc(f.desc || "")}">
      <span class="fp-sample" style="font-family:${f.css};background:${esc(bg)};color:${esc(fg)};font-weight:${$("#s_font").value === "bold" ? 700 : 400}">${esc(caseOf("You're watching."))}</span>
      <span class="fp-name">${esc(f.name)}</span></button>`).join("");
    $$("[data-font]", $("#fontgrid")).forEach((x) => (x.onclick = () => { $("#s_fontid").value = x.dataset.font; drawFonts(); preview(); }));
  };
  $$("#s_bg, #s_fg, #s_font, #s_case").forEach((x) => x.addEventListener("input", drawFonts));
  drawFonts();
  $$("#s_bg, #s_fg, #s_fontid, #s_font, #s_size, #s_align, #s_case, #s_tag, #s_tagpos, #s_fontpath, #b_gap").forEach((x) => (x.oninput = x.onchange = preview));
  $("#play").onclick = async () => {
    if (playing) { clearTimeout(playing); playing = null; $("#play").textContent = "▶ Play"; return; }
    $("#play").textContent = "■ Stop";
    const data = collect(), urls = await Promise.all(data.cards.map((_, i) => renderCardImg(data, i)));
    const gap = data.gap * 1000; let i = 0;
    const step = () => {
      if (i >= urls.length) { playing = null; $("#play").textContent = "▶ Play"; preview(); return; }
      $("#pimg").src = ""; $("#pimg").style.visibility = "hidden";
      playing = setTimeout(() => { $("#pimg").style.visibility = "visible"; $("#pimg").src = urls[i];
        playing = setTimeout(step, data.cards[i++].seconds * 1000); }, gap);
    };
    step();
  };
  $("#save").onclick = async () => {
    try { const saved = await api("POST", "bumpers", collect()); toast("Saved"); if (id === "new") location.hash = "#/bumper/" + saved.id; }
    catch (e) { toast(e.message, true); }
  };
  drawCards(); preview();
}

// --------------------------------------------------------------------------- guide
async function showGuide() {
  const g = await api("GET", "guide?hours=3");
  const span = g.end - g.start, pct = (t) => ((Math.max(g.start, Math.min(g.end, t)) - g.start) / span) * 100;
  const slots = []; for (let t = g.start; t < g.end; t += 1800) slots.push(t);
  const rows = g.channels.filter((c) => c.type !== "guide").map((c) => `<div class="gr">
      <div class="cc"><span class="n">${esc(c.number)}</span><img src="${c.logo}" alt=""><span>${nm(c.name)}</span></div>
      <div class="track">${c.entries.filter((e) => e.end > g.start && e.start < g.end).map((e) => {
        const cur = e.start <= g.now && g.now < e.end;
        return `<div class="prog ${cur ? "cur" : ""}" style="left:${pct(e.start)}%;width:calc(${pct(e.end) - pct(e.start)}% - 3px)" title="${esc(e.title + (e.subtitle ? " — " + e.subtitle : "") + "\n" + fmtTime(e.start) + "–" + fmtTime(e.end) + "\n\n" + (e.overview || ""))}">
          ${e.start < g.start ? "◀ " : ""}<b>${nm(e.title)}</b><br><span class="s">${nm(e.subtitle || "")}</span></div>`;
      }).join("")}</div></div>`).join("");
  view.innerHTML = `<div class="row" style="margin-bottom:16px"><h1 style="margin:0">What's on</h1><span class="spacer"></span><span class="sub">${fmtDay(g.now)}</span></div>
    <div class="eguide"><div class="hdr"><div class="cc">Channel</div><div class="track">${slots.map((t) => `<div class="slot" style="left:${pct(t)}%">${fmtTime(t)}</div>`).join("")}
      <div class="nowline" style="left:${pct(g.now)}%"></div></div></div>${rows || '<div class="empty">No channels yet.</div>'}</div>`;
  timer = setInterval(() => { if (!document.hidden) showGuide(); }, 60000);
}

// --------------------------------------------------------------------------- appearance
// One theme in the gallery. Built-in ones can be edited in place, copied, exported and hidden; your own edited,
// copied, exported (and deleted, from the builder).
function themeCard(t) {
  return `<div class="theme" role="button" tabindex="0" data-theme="${t.id}">
    <div class="sw">${t.swatch.map((c) => `<i style="background:${c}"></i>`).join("")}</div>
    <b style="font-family:${fontCss(t.fonts.display)}"><span data-noi18n>${esc(t.name)}</span>${t.custom ? ' <span class="badge">yours</span>' : t.modified ? ' <span class="badge">edited</span>' : ""}${t.hidden ? ' <span class="badge off">hidden</span>' : ""}</b><small>${esc(t.desc || "")}</small>
    <span class="row themeacts" style="gap:6px;margin-top:auto">
      <a class="btn small" href="#/theme/${t.id}" data-edit title="${t.custom ? "Change this theme" : "Change this built-in theme (you can put it back)"}">✎ Edit</a>
      <a class="btn small" href="#/theme/new~${t.id}" data-edit title="Make a new theme that starts as a copy of this one">⧉ Copy</a>
      <a class="btn small" href="/api/themes/${t.id}/export" download data-edit title="Save this theme to a file you can share or keep" aria-label="Export">⬇</a>
      ${t.builtin ? (t.hidden ? `<button class="btn small" data-show="${t.id}" data-edit>Show</button>`
        : `<button class="btn small" data-hide="${t.id}" data-edit title="Take this theme out of the lists" aria-label="Hide">${ic("eyeoff")}</button>`) : ""}
      ${t.modified ? `<button class="btn small" data-reset="${t.id}" data-edit title="Put this built-in theme back to how it came">↺</button>` : ""}
    </span></div>`;
}
async function showAppearance() {
  const [TH, s] = await Promise.all([loadThemes(true), api("GET", "settings"), loadDefs()]);
  const S = (...keys) => advAt(s, DEFS.settings, keys);
  let cur = s.theme || "classic", uiFont = s.ui_font || "theme", saved = { cur, uiFont };
  const T = () => TH.themes.find((t) => t.id === cur) || TH.themes[0];
  view.innerHTML = `<div class="row" style="margin-bottom:16px"><h1 style="margin:0">Appearance</h1><span class="spacer"></span>
      <span class="sub" id="unsaved" style="display:none;color:var(--accent)">Previewing — not saved yet</span>
      <button class="btn" id="revert" style="display:none">Revert</button><button class="btn primary" id="save">Save</button></div>
    <div class="stack pagestack">
    <div class="card" id="branding"><h2>Branding</h2>
      <p class="sub" style="margin-top:0">Your station's name and logos, everywhere: the guide and weather channels, Up Next cards, bumpers' <code>{station}</code>,
        the TV page and remote, this page, browser and phone icons, and the name Jellyfin shows for the tuner. Leave everything as it is for the Bumperline look.</p>
      <div class="form">
        <label class="f">Station name<input type="text" id="br_name" value="${esc(s.station_name || BRAND.name)}" maxlength="80"></label>
        <label class="f${S("station_short")}">Short name (app name, tab title)<input type="text" id="br_short" value="${esc(s.station_short || "")}" placeholder="${esc(BRAND.short)}" maxlength="30"></label>
        <label class="f${S("brand_color")}">Brand colour (app icon &amp; TV app background)<input type="color" id="br_color" value="${esc(BRAND.color || "#0b1a4a")}"></label>
        <label class="check wide${S("brand_recolor")}"><input type="checkbox" id="br_recolor" ${BRAND.recolor ? "checked" : ""}> Recolour the logos to match each theme
          <span class="sub">(for one-colour logos on a transparent background; untick for full-colour logos)</span></label>
      </div>
      <div class="brandgrid">
        ${[["wordmark", "Wide logo", "Guide header, TV page start screen, welcome screen. A wide PNG with a transparent background works best."],
           ["mark", "Small logo", "Admin header, Up Next cards, weather header, the remote. Roughly square or a little wide."],
           ["icon", "App icon", "Browser tab, phone home screen and the TV app icon. Square. If you don't upload one, it's made from the small logo on the brand colour."]]
          .map(([k, l, d]) => `<div class="brandslot"><b>${l}</b><div class="brandprev ${k === "icon" ? "sq" : ""}"><img data-brandimg="${k}" class="${k === "icon" ? "" : "brandart"}" alt=""></div>
            <div class="sub">${d}</div><input type="file" accept="image/*" data-brandfile="${k}" style="display:none">
            <div class="row" style="gap:6px"><button class="btn small" data-brandup="${k}">Upload…</button>
              <button class="btn small" data-brandrm="${k}" ${BRAND.custom && BRAND.custom[k] ? "" : "disabled"}>Use default</button></div></div>`).join("")}
      </div>
      <div class="row" style="margin-top:12px"><button class="btn primary" id="br_save">Save branding</button>
        <a class="btn adv" href="/api/brand/tvapp-kit.zip" title="Icon, banner and name for building the Android TV app with your branding">⬇ TV app branding kit</a>
        <span class="spacer"></span><button class="btn small danger" id="br_reset">Back to the Bumperline default</button></div></div>
    <div class="card"><h2>Station theme</h2>
      <p class="sub" style="margin-top:0">One look for the guide channel, the “Up Next” and standby cards, the Up Next banner, this admin page, the TV page and the phone remote.
        Each channel can pick a different theme in its own settings.</p>
      <div class="themes" id="themes">${TH.themes.filter((t) => !t.hidden || t.id === cur).map(themeCard).join("")}
        <a class="theme" href="#/theme/new~${esc(s.theme || "classic")}" style="text-decoration:none;align-items:center;justify-content:center;min-height:150px;border-style:dashed">
          <b style="font-size:34px;line-height:1">＋</b><b>Create a theme</b><small>Start from the current theme and change anything: colours, fonts, boxes, decorations, your own header picture.</small></a>
        <button type="button" class="theme" id="th_import" style="align-items:center;justify-content:center;min-height:150px;border-style:dashed">
          <b style="font-size:30px;line-height:1">⬆</b><b>Import a theme</b><small>Add a theme from a file someone exported (or one you kept).</small></button>
        <input type="file" id="th_importfile" accept=".json,application/json" hidden></div>
      ${TH.themes.some((t) => t.hidden && t.id !== cur) ? `<details class="hiddenthemes"><summary>Hidden themes (${TH.themes.filter((t) => t.hidden && t.id !== cur).length})</summary>
        <p class="sub">Out of the lists here and on each channel. A channel that already uses one keeps it.</p>
        <div class="row" style="flex-wrap:wrap;gap:8px">${TH.themes.filter((t) => t.hidden && t.id !== cur).map((t) => `<span class="hiddentheme"><span class="sw">${t.swatch.map((c) => `<i style="background:${c}"></i>`).join("")}</span>
          <b data-noi18n>${esc(t.name)}</b><button class="btn small" data-show="${t.id}">Show</button></span>`).join("")}</div></details>` : ""}</div>
    <div class="card"><h2>Preview: <span id="pvname"></span></h2>
      <div class="prevpair"><div><div class="sub">Guide channel</div><img id="pv_guide" alt=""></div><div><div class="sub">Up Next card</div><img id="pv_slate" alt=""></div></div></div>
    <div class="card${(s.ui_font || "theme") === "theme" ? " adv" : ""}" id="fonts"><h2>Fonts</h2><div class="form">
      <label class="f">Admin page, TV page &amp; remote<select id="ui_font">${fontOptions(uiFont, T().fonts.ui)}</select></label>
      <div class="fontsample wide" id="ui_sample">The quick brown fox · 8:30 PM · となりのアニメ</div></div>
      <p class="sub">Guide channel fonts are set on the guide channel itself (Channels → TV Guide). Clock fonts are per channel, under On-screen graphics → Clock.</p>
      <h3>Font library</h3>
      <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(260px,1fr))">${TH.fonts.filter((f) => f.id !== "system").map((f) =>
        `<div class="subcard" style="margin:0"><div style="font-family:${f.css};font-size:26px;white-space:nowrap;overflow:hidden">${f.kind === "clock" ? "12:34" : f.cjk ? "Aa 8:30 あア字" : "Aa 8:30 Rewind"}</div>
         <b>${esc(f.name)}</b><div class="sub">${esc(f.desc)}</div></div>`).join("")}</div>
      <p class="sub">Add your own: drop <b>.ttf</b> or <b>.otf</b> files into <code>${esc(TH.fonts_folder)}</code>, then reload this page. They appear under “Your fonts” in every font menu.</p></div>
    </div>`;
  // ---- branding
  const brandImgs = () => $$("[data-brandimg]").forEach((im) => {
    const k = im.dataset.brandimg;
    im.src = (k === "icon" ? "/static/icon-192.png" : `/brand/${k}.png`) + `?v=${BRAND.version}&t=${Date.now()}`;
  });
  const brandRefresh = async (b) => {
    Object.assign(BRAND, b);
    $("#station").textContent = BRAND.name;
    $$(".brand img, .mbar .mark").forEach((im) => (im.src = `/brand/mark.png?v=${BRAND.version}&s=128`));
    $$("[data-brandrm]").forEach((x) => (x.disabled = !(BRAND.custom && BRAND.custom[x.dataset.brandrm])));
    $("#br_recolor").checked = !!BRAND.recolor;
    brandImgs(); apply();
  };
  brandImgs();
  $$("[data-brandup]").forEach((b) => (b.onclick = () => $(`[data-brandfile="${b.dataset.brandup}"]`).click()));
  $$("[data-brandfile]").forEach((f) => (f.onchange = async () => {
    const file = f.files[0]; if (!file) return;
    try { brandRefresh(await api("POST", "brand/" + f.dataset.brandfile, undefined, file)); toast("Logo updated"); } catch (e) { toast(e.message, true); }
    f.value = "";
  }));
  $$("[data-brandrm]").forEach((b) => (b.onclick = async () => {
    try { brandRefresh(await api("DELETE", "brand/" + b.dataset.brandrm)); toast("Back to the default artwork"); } catch (e) { toast(e.message, true); }
  }));
  $("#br_save").onclick = async () => {
    const name = $("#br_name").value.trim();
    try {
      await api("POST", "settings", { station_name: name === "Bumperline" ? "" : name, station_short: $("#br_short").value.trim(),
        brand_color: $("#br_color").value, brand_recolor: $("#br_recolor").checked });
      brandRefresh(await api("GET", "brand")); toast("Branding saved");
    } catch (e) { toast(e.message, true); }
  };
  $("#br_reset").onclick = async () => {
    if (!confirm("Remove your logos and name and go back to the Bumperline branding?")) return;
    try { const b = await api("POST", "brand/reset"); $("#br_name").value = b.name; $("#br_short").value = ""; $("#br_color").value = b.color; brandRefresh(b); toast("Bumperline branding restored"); }
    catch (e) { toast(e.message, true); }
  };
  const apply = () => {
    $$("[data-theme]").forEach((b) => b.classList.toggle("on", b.dataset.theme === cur));
    $("#themecss").href = `/theme.css?theme=${cur}&font=${encodeURIComponent($("#ui_font").value)}`;
    $("#pvname").textContent = T().name;
    $("#pv_guide").src = `/api/themes/${cur}/guide.jpg?t=${Date.now()}`;
    $("#pv_slate").src = `/api/themes/${cur}/slate.jpg?t=${Date.now()}`;
    sampleFont($("#ui_sample"), resolveFont($("#ui_font").value, T().fonts.ui));
    const changed = cur !== saved.cur || $("#ui_font").value !== saved.uiFont;
    $("#unsaved").style.display = $("#revert").style.display = changed ? "" : "none";
    $("#save").classList.toggle("dirty", changed);
  };
  $$("[data-edit]").forEach((a) => a.addEventListener("click", (e) => e.stopPropagation()));
  // hide / show / reset built-in themes, and import
  const redo = async () => { THEMES = null; await showAppearance(); };
  const guardUnsaved = () => cur === saved.cur && $("#ui_font").value === saved.uiFont || confirm("That reloads this page. Leave the theme you're previewing unsaved?");
  $$("[data-hide]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    const t = TH.themes.find((x) => x.id === b.dataset.hide);
    if (t.id === saved.cur) return toast("That's the station's theme: pick another one and save first.", true);
    if (!guardUnsaved()) return;
    try { await api("POST", `themes/${t.id}/hide`); toast(`“${t.name}” hidden. It's under Hidden themes, below the list.`); leaveGuard = null; redo(); } catch (err) { toast(err.message, true); }
  }));
  $$("[data-show]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    if (!guardUnsaved()) return;
    try { await api("POST", `themes/${b.dataset.show}/show`); leaveGuard = null; redo(); } catch (err) { toast(err.message, true); }
  }));
  $$("[data-reset]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    const t = TH.themes.find((x) => x.id === b.dataset.reset);
    if (!confirm(`Put “${t.name}” back to how it came? Your changes to it are thrown away.`)) return;
    try { await api("POST", `themes/${t.id}/reset`); $("#themecss").href = `/theme.css?v=${Date.now()}`; toast("Back to the original"); leaveGuard = null; redo(); } catch (err) { toast(err.message, true); }
  }));
  $("#th_import").onclick = () => $("#th_importfile").click();
  $("#th_importfile").onchange = async () => {
    const f = $("#th_importfile").files[0]; $("#th_importfile").value = "";
    if (!f) return;
    try {
      const spec = await api("POST", "themes/import", undefined, f);
      toast(`“${spec.name}” imported`); leaveGuard = null; THEMES = null; location.hash = "#/theme/" + spec.id;
    } catch (err) { toast(err.message, true); }
  };
  $$("[data-theme]").forEach((b) => (b.onclick = () => {
    cur = b.dataset.theme;
    const v = $("#ui_font").value; $("#ui_font").innerHTML = fontOptions(v, T().fonts.ui);
    apply();
  }));
  $("#ui_font").onchange = apply;
  $("#revert").onclick = () => { cur = saved.cur; $("#ui_font").innerHTML = fontOptions(saved.uiFont, T().fonts.ui); apply(); };
  $("#save").onclick = async () => {
    try {
      await api("POST", "settings", { theme: cur, ui_font: $("#ui_font").value });
      saved = { cur, uiFont: $("#ui_font").value }; THEMES = null; await loadThemes();
      $("#themecss").href = `/theme.css?v=${Date.now()}`; apply();
      toast("Theme saved — the guide channel and TV pages update within a few seconds");
    } catch (e) { toast(e.message, true); }
  };
  leaveGuard = (silent) => {
    const changed = cur !== saved.cur || $("#ui_font")?.value !== saved.uiFont;
    if (!changed) return true;
    if (silent || confirm("Leave without saving the new theme?")) { $("#themecss").href = `/theme.css?v=${Date.now()}`; return true; }
    return false;
  };
  apply();
}


// --------------------------------------------------------------------------- theme builder
const COLOR_GROUPS = [
  ["Guide channel", [["bg", "Background"], ["head1", "Header (top)"], ["head2", "Header (bottom)"], ["chan", "Channel column"],
    ["chan_text", "Channel names"], ["num", "Channel numbers"], ["filler", "Station-break boxes"], ["cell_border", "Box borders"],
    ["cell_text", "Programme text"], ["timebar", "Time bar"], ["timebar_text", "Time bar text"], ["spot_bg", "Spotlight panel"],
    ["spot_border", "Spotlight border"], ["track", "Progress track"], ["now", "“Now” line"]]],
  ["Text & highlights (everywhere)", [["text", "Main text"], ["muted", "Secondary text"], ["accent", "Highlight"],
    ["accent2", "Second highlight (Up Next banner, selections)"], ["on_accent", "Text on highlight buttons"]]],
  ["Admin page, TV page & remote", [["page", "Page background"], ["panel", "Cards"], ["panel2", "Buttons & raised areas"],
    ["line", "Borders"], ["input", "Text boxes"]]],
];
const CELL_LABELS = { flat: "Flat", bevel: "Bevelled 3-D", round: "Rounded", cut: "Cut corners", deco: "Double frame (art deco)",
  chunky: "Chunky outline + shadow", glow: "Outlined (good with glow)", epg: "Listings grid", gloss: "Glossy", outline: "Thin outline", pixel: "Pixel",
  soft3d: "Raised & rounded (early 2000s)", glass: "Frosted glass (2040)", metal: "Steel menu frame (16-bit)" };
const DECO_LABELS = { none: "None", stripes: "Diagonal stripes", vhs: "Rainbow bars + scanlines", rainbow70s: "’70s rainbow",
  circuit: "Circuit grid + corner brackets", sunburst: "Sunburst + stepped frame", memphis: "Memphis shapes (uses your box colours)",
  outrun: "Sunset + neon grid", teletext: "Teletext mosaic", tokyo: "Red sun + pinstripes", bubbles: "Bubbles + grass",
  crt: "CRT scanlines + vignette", starburst: "Atomic starbursts", pixel: "Pixel stars + mountains", aurora: "Soft glow",
  newsdesk: "News desk stripes", halftone: "Halftone + zaps", newsprint: "Newsprint rules", checker: "Neon + checkerboard",
  titlebar: "Grey window, navy title bar", hillside: "Green hill, blue sky, blue title bar", glassdesk: "Light swooshes + glass title bar",
  lightstream: "Streams of light + particles (2040)", cavern: "Alien cavern, crystals + room map (16-bit)",
  mural: "Rainbow echo lines (spray-paint mural)", street: "Striped wall + jagged cel-shaded outline",
  cyberdeck: "Hanging cables + console strip (inked cyberpunk)", vapor: "Pastel sunset, palms + grid floor (vaporwave)",
  dither: "Drifting characters + dotted gradient (terminal)" };
const BANNER_DEFAULT = { file: "", fit: "cover", x: 50, y: 50, dim: 30, blur: 0, through: 0 };
const PAGE_STYLE_LABELS = { soft: "Soft (rounded cards)", square: "Square corners", chunky: "Chunky outlines + shadows", glow: "Glowing edges", glass: "Frosted glass" };
const PAGE_PATTERN_LABELS = { none: "None", grid: "Grid", dots: "Dots", scanlines: "Scanlines", stripes: "Stripes" };
const FONT_ROLE_LABELS = [["ui", "Admin, TV page & remote text"], ["display", "Headings"], ["guide", "Guide listings"],
  ["guide_display", "Guide clock & channel numbers"], ["clock", "On-screen clock (channels set to “theme default”)"]];

// ---- guide channel header layout (mirrors GUIDE_HEADER_DEFAULT in config.py)
const GH_DEFAULT = { align: "center", split: 34, swap: false, divider: true, gap: 100, block_x: 0, block_y: 0,
  logo_x: 0, logo_y: 0, clock: true, clock_size: 100, clock_x: 0, clock_y: 0, date: "long", date_size: 100, date_x: 0, date_y: 0,
  spot: true, spot_art: "wide", art_side: "right", spot_label: "pill", spot_progress: true, spot_seconds: 8, spot_margin: 22,
  spot_x: 0, spot_y: 0 };
const GH_PRESETS = [
  ["Centred", {}],
  ["Classic (left)", { align: "left", split: 40, divider: false, spot_art: "poster", art_side: "left", spot_label: "text" }],
  ["Big clock", { clock_size: 135, date_size: 110, gap: 70, split: 38 }],
  ["Box on the left", { swap: true }],
  ["Clock only", { spot: false, clock_size: 150, date_size: 130 }],
];
function ghVal(k, v) { return ["split", "gap", "clock_size", "date_size"].includes(k) ? v + "%" : k === "spot_seconds" ? v + " s" : k === "spot_margin" ? v + " px" : (v > 0 ? "+" : "") + v + " px"; }
function guideLayoutHTML(saved) {
  const g = { ...GH_DEFAULT, ...(saved || {}) };
  const rng = (k, label, min, max, step = 1) => `<label class="f ghs">${label} <b data-ghv="${k}">${ghVal(k, g[k])}</b>
    <input type="range" data-gh="${k}" min="${min}" max="${max}" step="${step}" value="${g[k]}" aria-label="${esc(label)}"></label>`;
  const move = (p, what) => rng(p + "_x", `${what}: left / right`, -150, 150, 2) + rng(p + "_y", `${what}: up / down`, -100, 100, 2);
  const pick = (k, label, opts) => `<label class="f">${label}<select data-gh="${k}">${opts.map(([v, l]) => `<option value="${v}" ${g[k] === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
  const chk = (k, label) => `<label class="check"><input type="checkbox" data-gh="${k}" ${g[k] ? "checked" : ""}> ${label}</label>`;
  return `<h3>Header layout</h3>
  <p class="sub" style="margin-top:0">Where the logo, clock, date and the “Now on” box sit at the top of the guide. The preview updates as you go.</p>
  <div class="row ghpresets"><span class="sub">Start from:</span>${GH_PRESETS.map(([n], i) => `<button class="btn small" data-ghp="${i}">${n}</button>`).join("")}
    <span class="spacer"></span><button class="btn small" id="gh_reset">Reset layout</button></div>
  <details class="ghgrp" open><summary>Logo, clock &amp; date</summary><div class="form">
    ${pick("align", "Line them up", [["center", "Centred"], ["left", "On the left"], ["right", "On the right"]])}
    ${rng("split", "Column width", 20, 60)}
    ${rng("gap", "Space between them", 0, 300, 10)}
    ${move("block", "Move all three")}
    <div class="wide ghsub">Logo <span class="sub">(its size is set above)</span></div>
    ${move("logo", "Logo")}
    <div class="wide ghsub">Clock</div>
    ${chk("clock", "Show the clock")}
    ${rng("clock_size", "Clock size", 50, 200, 5)}
    ${move("clock", "Clock")}
    <div class="wide ghsub">Date</div>
    ${pick("date", "Date", [["long", "Wednesday, December 2"], ["short", "Wed, Dec 2"], ["numeric", "12/02/26"], ["none", "Don't show the date"]])}
    ${rng("date_size", "Date size", 50, 200, 5)}
    ${move("date", "Date")}
  </div></details>
  <details class="ghgrp" open><summary>“Now on” box</summary><div class="form">
    ${chk("spot", "Show the “Now on” box")}
    ${chk("swap", "Put it on the left")}
    ${chk("divider", "Line between it and the clock")}
    ${pick("spot_art", "Picture", [["wide", "Wide (a scene from the show)"], ["poster", "Poster"], ["none", "No picture"]])}
    ${pick("art_side", "Picture side", [["right", "Right"], ["left", "Left"]])}
    ${pick("spot_label", "“Now on” label", [["pill", "Coloured badge"], ["text", "Plain text"]])}
    ${chk("spot_progress", "Progress bar")}
    ${rng("spot_seconds", "Each channel shows for", 3, 60)}
    ${rng("spot_margin", "Space around the box", 0, 60, 2)}
    ${move("spot", "Box")}
  </div></details>`;
}
function ghRead() {
  const o = {};
  $$("[data-gh]").forEach((el) => { o[el.dataset.gh] = el.type === "checkbox" ? el.checked : el.tagName === "SELECT" ? el.value : +el.value; });
  return o;
}
function ghWrite(vals) {
  $$("[data-gh]").forEach((el) => {
    const k = el.dataset.gh, v = vals[k];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v;
    const lab = $(`[data-ghv="${k}"]`); if (lab) lab.textContent = ghVal(k, +v);
  });
  ghDepends();
}
function ghDepends() {          // grey out what doesn't apply
  const g = ghRead();
  const off = (k, yes) => { const el = $(`[data-gh="${k}"]`); if (el) { el.disabled = yes; el.closest("label").classList.toggle("dim", yes); } };
  ["clock_size", "clock_x", "clock_y"].forEach((k) => off(k, !g.clock));
  ["date_size", "date_x", "date_y"].forEach((k) => off(k, g.date === "none"));
  ["swap", "divider", "spot_art", "art_side", "spot_label", "spot_progress", "spot_seconds", "spot_margin", "spot_x", "spot_y", "split"].forEach((k) => off(k, !g.spot));
  if (g.spot) off("art_side", g.spot_art === "none");
}
function wireGuideLayout(changed) {
  $$("[data-gh]").forEach((el) => el.addEventListener(el.type === "range" ? "input" : "change", () => {
    const lab = $(`[data-ghv="${el.dataset.gh}"]`); if (lab) lab.textContent = ghVal(el.dataset.gh, +el.value);
    ghDepends(); changed();
  }));
  $$("[data-gh][type=range]").forEach((el) => el.addEventListener("dblclick", () => {     // double-click a slider: back to its default
    el.value = GH_DEFAULT[el.dataset.gh]; el.dispatchEvent(new Event("input"));
  }));
  $$("[data-ghp]").forEach((b) => (b.onclick = () => { ghWrite({ ...GH_DEFAULT, ...GH_PRESETS[+b.dataset.ghp][1] }); changed(); }));
  $("#gh_reset").onclick = () => { ghWrite(GH_DEFAULT); changed(); };
  ghDepends();
}

async function apiImage(path, body) {
  const r = await fetch("/api/" + path, { method: "POST", headers: { "Content-Type": "application/json", "X-Unlock": unlockTok() }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.text()).slice(0, 200));
  return URL.createObjectURL(await r.blob());
}

const CRT_STYLES = [["", "Off"], ["scanlines", "Scanlines"], ["tv90", "90s TV"], ["arcade", "Arcade monitor"], ["vhs", "VHS tape"], ["bw", "Black & white set"]];
const CRT_NOTES = {
  scanlines: "Just the dark lines between the rows of the picture, and slightly darker edges. Sharp, and almost no extra work.",
  tv90: "The living-room set: scanlines, a softer picture, colours that bleed a little, darker edges. A little extra work.",
  arcade: "A sharp picture with deep scanlines and vivid colours, like an arcade cabinet or a studio monitor. A little extra work.",
  vhs: "A worn tape: soft, colours smeared off to one side, grain, and the torn line at the bottom of the picture. The grain makes this the heaviest look.",
  bw: "A black-and-white set: no colour, grain, soft, with heavy dark edges. The grain makes this one of the heavier looks.",
};
const RES_NAMES = { "854x480": "480p (854 × 480)", "1280x720": "720p (1280 × 720)", "1920x1080": "1080p (1920 × 1080)", "2560x1440": "1440p (2560 × 1440)", "3840x2160": "4K (3840 × 2160)" };
// A theme has parts with settings of their own (mirrors normalize() in themes.py)
const PART_DEF = {
  slate: { colors: {}, pos: "left", width: 70, panel: 91, channel: true, episode: true, time: true, mark: true, label: "", starting: "" },
  weather: { colors: {}, title: "", dots: true, panel: 97 },
  recap: { was: "", next: "", after: "", only: "", sign: "both", center: true },
};
// a part's own colours: [key, label, the theme colour it stands in for, under Advanced options?]
const PART_COLORS = {
  slate: [["bg1", "Background (top)", "head1"], ["bg2", "Background (bottom)", "head2"], ["panel", "Box", "spot_bg"], ["accent", "Heading & highlights", "accent"],
    ["border", "Box border", "spot_border", 1], ["text", "Titles", "text", 1], ["muted", "Small text", "muted", 1]],
  weather: [["band", "Top band", "chan"], ["band_text", "Top band text", "chan_text"], ["panel", "Panel", "spot_bg"], ["accent", "Highlights", "accent"],
    ["bg1", "Background (top)", "head1", 1], ["bg2", "Background (bottom)", "head2", 1], ["border", "Panel border", "spot_border", 1], ["text", "Main text", "text", 1],
    ["muted", "Small text", "muted", 1], ["bar", "Bottom bar", "timebar", 1]],
};
const TB_TABS = [["start", "Basics"], ["guide", "Guide"], ["slate", "Up Next card"], ["recap", "Recap card"], ["weather", "Weather"], ["pages", "Pages"]];
const TB_KINDS = [["guide", "Guide"], ["slate", "Up Next"], ["recap", "Recap"], ["weather", "Weather"]];
// where things are in the previews, in % of the picture: [left, top, width, height]
const TB_R = { head: [0, 0, 100, 41.7], grid: [19.5, 47.2, 80.5, 52.8], chan: [0, 47.2, 19.5, 52.8], num: [0, 47.2, 5.5, 52.8], time: [0, 41.7, 100, 5.5],
  spot: [35.4, 3.2, 62.6, 35.4], logo: [1, 2, 33, 38], wband: [0, 0, 100, 11.8], wtitle: [8.5, 1.5, 26, 9], wdots: [46, 6, 8, 4.5], wpanel: [3, 13.5, 94, 72.5], wbar: [0, 88.5, 100, 11.5] };
const tbSlateBox = (P) => { const w = P.slate.width, x = P.slate.pos === "left" ? 3.6 : P.slate.pos === "center" ? (100 - w) / 2 : 96.4 - w; return [x, 34.7, w, 47]; };
const tbRecapBox = (P) => { const b = tbSlateBox(P), w = P.recap.center ? Math.min(b[2], 78) : b[2]; return [P.recap.center ? (100 - w) / 2 : b[0], 15.3, w, 69.4]; };
const tbRecapRow = (i) => (P) => { const b = tbRecapBox(P); return [b[0], 19 + 16.1 * i, b[2], 15.5]; };
// plain-language help for the builder: option → [what it does, the preview it shows in, where]
const TB_HELP = {
  quick: ["Pick four colours and every other colour is worked out for you. You can still change any single colour on the other tabs."],
  palettes: ["Ready-made sets of colours. Click one to try it; nothing is saved until you press Save."],
  pairs: ["Fonts that go well together. Each font can also be chosen by itself under Advanced options."],
  finish: ["How shiny everything looks, from glossy to completely flat."],
  light: ["For pale backgrounds: uses the dark version of the logo artwork and light panels on the TV page."],
  brand: ["The colour of the station artwork in the corner of the guide and the cards.", "guide", TB_R.logo],
  "c.text": ["The main text everywhere: titles on the guide, the cards and the pages."],
  "c.muted": ["Smaller, quieter text: episode names, times and notes."],
  "c.accent": ["The highlight colour: the clock, headings like UP NEXT, buttons and links."],
  "c.accent2": ["A second highlight for the Up Next banner and for selections."],
  "c.on_accent": ["The text on buttons filled with the highlight colour."],
  banner: ["Your own picture across the top of the guide, behind the logo, the clock and the “Now on” box.", "guide", TB_R.head],
  deco: ["The artwork drawn across the guide's header. Choose None for plain colour or your own picture.", "guide", TB_R.head],
  cell: ["The shape and style of the programme boxes.", "guide", TB_R.grid],
  radius: ["How round the corners of the boxes are.", "guide", TB_R.grid],
  gap: ["The space between one programme box and the next.", "guide", TB_R.grid],
  cells: ["The colours of the programme boxes. With more than one, they take turns along each row.", "guide", TB_R.grid],
  "c.bg": ["The colour behind the programme boxes.", "guide", TB_R.grid],
  "c.head1": ["The top of the header's colour blend.", "guide", TB_R.head],
  "c.head2": ["The bottom of the header's colour blend.", "guide", TB_R.head],
  "c.chan": ["The column of channels down the left side.", "guide", TB_R.chan],
  "c.chan_text": ["The channel names in the left column.", "guide", TB_R.chan],
  "c.num": ["The channel numbers.", "guide", TB_R.num],
  "c.filler": ["Boxes for station breaks and for times with nothing listed.", "guide", TB_R.grid],
  "c.cell_border": ["The outline of each programme box.", "guide", TB_R.grid],
  "c.cell_text": ["The programme titles inside the boxes.", "guide", TB_R.grid],
  "c.timebar": ["The strip of times above the listings.", "guide", TB_R.time],
  "c.timebar_text": ["The times written on that strip.", "guide", TB_R.time],
  "c.spot_bg": ["The “Now on” box in the header. The Up Next cards and the weather panels use it too, unless they have their own colour.", "guide", TB_R.spot],
  "c.spot_border": ["The outline of the “Now on” box.", "guide", TB_R.spot],
  "c.track": ["The empty part of the progress bar in the “Now on” box.", "guide", TB_R.spot],
  "c.now": ["The line that marks the current time on the listings.", "guide", TB_R.grid],
  "slate.pic": ["A picture behind the Up Next and recap cards, instead of the theme's colours and decoration.", "slate", [0, 0, 100, 100]],
  "slate.pos": ["Which side of the screen the box sits on.", "slate", tbSlateBox],
  "slate.width": ["How wide the box is.", "slate", tbSlateBox],
  "slate.panel": ["How solid the box is. Lower lets the background show through.", "slate", tbSlateBox],
  "slate.channel": ["The channel's logo (or its number and name) above the box.", "slate", (P) => [tbSlateBox(P)[0], 6, 26, 25]],
  "slate.episode": ["The season, episode number and episode name under the title.", "slate", tbSlateBox],
  "slate.time": ["The line that says when the show starts.", "slate", tbSlateBox],
  "slate.mark": ["The station artwork in the corner.", "slate", (P) => (P.slate.pos === "right" ? [1.5, 82, 16, 16] : [82.5, 82, 16, 16])],
  "slate.label": ["The small heading at the top of the box. Leave it empty for the usual words.", "slate", tbSlateBox],
  "slate.starting": ["The line with the start time. Write {time} where the time goes.", "slate", tbSlateBox],
  "slate.colors": ["The cards use the theme's colours until you choose their own here. ↺ goes back to the theme's colour.", "slate", tbSlateBox],
  "recap.was": ["The words before the show that just ended.", "recap", tbRecapRow(0)],
  "recap.next": ["The words before the show that's about to start.", "recap", tbRecapRow(1)],
  "recap.after": ["The words before the show after that one.", "recap", tbRecapRow(2)],
  "recap.only": ["The sign-off before the channel's logo or name.", "recap", (P) => { const b = tbRecapBox(P); return [b[0], 68, b[2], 15.5]; }],
  "recap.sign": ["How the card signs off: with the channel's logo, its name, or both. A channel without a logo shows its name.", "recap", (P) => { const b = tbRecapBox(P); return [b[0], 68, b[2], 15.5]; }],
  "recap.center": ["Centres the box and its words. Off, it sits where the Up Next box does.", "recap", tbRecapBox],
  "weather.pic": ["A picture behind the weather screens, instead of the theme's colours and decoration.", "weather", [0, 0, 100, 100]],
  "weather.title": ["The name at the top of every weather screen. Leave it empty for “Local Weather”.", "weather", TB_R.wtitle],
  "weather.dots": ["The row of dots that shows which screen is up.", "weather", TB_R.wdots],
  "weather.panel": ["How solid the panel is. Lower lets the background show through.", "weather", TB_R.wpanel],
  "weather.colors": ["The weather channel uses the theme's colours until you choose its own here. ↺ goes back to the theme's colour.", "weather", TB_R.wpanel],
  "c.page": ["The background of this admin page, the TV page and the remote."],
  "c.panel": ["Cards like this one."],
  "c.panel2": ["Buttons and raised areas."],
  "c.line": ["Borders and dividing lines."],
  "c.input": ["Text boxes and menus."],
};
let tbTab = "start";
async function showThemeBuilder(arg) {
  await loadThemes(true);
  const isNew = !arg || arg.startsWith("new");
  const from = isNew ? (arg || "new~classic").split("~")[1] || "classic" : arg;
  const info = THEMES.themes.find((x) => x.id === from) || {};
  const builtin = !isNew && !!info.builtin;        // a built-in theme, changed in place ("Back to the original" undoes it)
  const [t0, QUICK] = await Promise.all([api("GET", `themes/${from}/spec` + (builtin ? "?edit=1" : "")), api("GET", "themes/quick")]);
  let t = t0;
  if (isNew) { t = { ...t, id: "", desc: "", builtin: false }; if (!t.name.includes("(copy)")) t.name += " (copy)"; }
  const T_ = (x) => (window.t ? window.t(x) : x);
  let banner, P, cells, pk = "guide", deb, seq = 0, dirty = false, undoC = null;
  const livecss = document.createElement("style"); livecss.id = "tb_livecss"; document.head.appendChild(livecss);
  const PICS = [["tb_b", () => banner], ["tb_sb", () => P.slate.banner], ["tb_wb", () => P.weather.banner]];
  const BSL = [["x", "x"], ["y", "y"], ["dim", "dim"], ["blur", "blur"], ["thru", "through"]];
  const picCard = (pfx, help, title, blurb, where, extra = "") => `<div class="card" id="${pfx}card" data-h="${help}"><h2>${title}</h2>
      <p class="sub" style="margin-top:0">${blurb}</p>
      <div class="row" style="gap:12px;align-items:center;flex-wrap:wrap">
        <img id="${pfx}img" alt="" class="bannerthumb" style="display:none">
        <input type="file" id="${pfx}file" accept="image/*" hidden>
        <button class="btn" type="button" id="${pfx}up">Upload a picture…</button>
        <button class="btn small danger" type="button" id="${pfx}rm" style="display:none">Remove</button>
        <span class="sub" id="${pfx}note"></span></div>
      <div class="form" id="${pfx}opts" style="margin-top:10px;display:none">
        <label class="f">How it fits<select id="${pfx}fit"><option value="cover">Fill it (crop what doesn't fit)</option><option value="stretch">Stretch to fit</option><option value="tile">Repeat (a pattern)</option></select></label>
        <label class="f"><span>${where}: <b id="${pfx}dim_v" data-noi18n></b>%</span><input type="range" id="${pfx}dim" min="0" max="90"></label>
        <label class="f ${pfx}pos adv"><span>Left ↔ right: <b id="${pfx}x_v" data-noi18n></b>%</span><input type="range" id="${pfx}x" min="0" max="100"></label>
        <label class="f ${pfx}pos adv"><span>Top ↔ bottom: <b id="${pfx}y_v" data-noi18n></b>%</span><input type="range" id="${pfx}y" min="0" max="100"></label>
        <label class="f adv"><span>Blur: <b id="${pfx}blur_v" data-noi18n></b></span><input type="range" id="${pfx}blur" min="0" max="30"></label>
        ${extra}</div></div>`;
  const slider = (path, label, min, max, cls = "") => `<label class="f${cls}" data-h="${path}"><span>${label}: <b data-pv="${path}" data-noi18n></b>%</span><input type="range" data-p="${path}" min="${min}" max="${max}"></label>`;
  const check = (path, label, cls = "") => `<label class="check${cls}" data-h="${path}"><input type="checkbox" data-p="${path}"> ${label}</label>`;
  const words = (path, label, ph, cls = "") => `<label class="f${cls}" data-h="${path}">${label}<input type="text" data-p="${path}" maxlength="40" placeholder="${esc(ph)}"></label>`;
  const partColors = (part) => `<div class="card" data-h="${part}.colors"><h2>Colours</h2>
      <p class="sub" style="margin-top:0">${part === "slate" ? "The cards wear the theme's colours. Give them their own here if you'd like them to stand apart."
        : "The weather channel wears the theme's colours. Give it its own here if you'd like it to stand apart."}</p>
      <div class="form">${PART_COLORS[part].map(([k, label, src, adv]) => `<label class="f${adv ? " adv" : ""}"><span>${label} <span class="sub" data-pcn="${part}.${k}"></span></span>
        <span class="pcrow"><input type="color" data-pc="${part}.${k}" data-src="${src}"><button type="button" class="btn small" data-pcx="${part}.${k}" title="Use the theme's colour again">↺</button></span></label>`).join("")}</div></div>`;

  function build() {
    banner = { ...BANNER_DEFAULT, ...(t.banner || {}) };
    P = {};
    for (const k in PART_DEF) P[k] = { ...PART_DEF[k], ...(t[k] || {}) };
    for (const k of ["slate", "weather"]) { P[k].banner = { ...BANNER_DEFAULT, ...((t[k] || {}).banner || {}) }; P[k].colors = { ...((t[k] || {}).colors || {}) }; }
    cells = [...t.c.cells];
    const colorInput = (k, label, adv) => `<label class="f${adv ? " adv" : ""}" data-h="c.${k}">${label}<input type="color" data-c="${k}" value="${esc(t.c[k])}"></label>`;
    const sel = (id, opts, cur) => `<select id="${id}">${opts.map(([k, l]) => `<option value="${k}" ${cur === k ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    view.innerHTML = `<div class="row" style="margin-bottom:12px"><a href="#/appearance" class="btn small">← Appearance</a>
      <h1 style="margin:0">${isNew ? "New theme" : "Edit theme"}</h1>${builtin ? ' <span class="badge">built-in</span>' : ""}<span class="spacer"></span>
      ${!isNew ? `<a class="btn" id="tb_export" href="/api/themes/${esc(from)}/export" download title="Save this theme (as last saved) to a file you can share or keep">⬇ Export</a>` : ""}
      ${builtin ? (info.modified ? '<button class="btn danger" id="tb_reset">Back to the original</button>' : "") : !isNew ? '<button class="btn danger" id="tb_delete">Delete</button>' : ""}
      <button class="btn" id="tb_save">Save</button><button class="btn primary" id="tb_use">Save &amp; use for the station</button></div>
    <div class="tabs" id="tb_tabs" role="tablist">${TB_TABS.map(([k, l]) => `<button type="button" class="tab" role="tab" data-tbt="${k}">${l}</button>`).join("")}</div>
    <div class="editor tb"><div class="stack">
     <div class="stack" data-tbp="start">
      ${builtin ? `<p class="sub" style="margin:0">This is one of the built-in themes. Saving changes it on this server, everywhere it's used;
        <b>Back to the original</b> puts it back at any time. To keep the original as well, go back and choose <b>Copy</b> instead.</p>` : ""}
      <div class="card"><div class="form">
        <label class="f">Name<input type="text" id="tb_name" value="${esc(t.name)}" maxlength="40"></label>
        <label class="f">Start over from<select id="tb_base"><option value="">—</option>${THEMES.themes.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}</select></label>
        <label class="f wide adv">Description<input type="text" id="tb_desc" value="${esc(t.desc || "")}" maxlength="160" placeholder="optional"></label>
      </div></div>
      <div class="card" data-h="quick"><h2>Quick colours</h2>
        <p class="sub" style="margin-top:0">Choose four colours and the whole theme follows: the guide, the cards, the weather and the pages.</p>
        <div class="form four">
          <label class="f">Background<input type="color" data-q="bg"></label>
          <label class="f">Programme boxes<input type="color" data-q="main"></label>
          <label class="f">Highlight<input type="color" data-q="accent"></label>
          <label class="f">Second highlight<input type="color" data-q="accent2"></label></div>
        <h3 data-h="palettes">Or start from a ready-made set</h3>
        <div class="palgrid" data-h="palettes">${QUICK.palettes.map((p, i) => `<button type="button" class="pal" data-pal="${i}" title="${esc(p.name)}">
          <span class="sw4"><i style="background:${p.bg}"></i><i style="background:${p.main}"></i><i style="background:${p.accent}"></i><i style="background:${p.accent2}"></i></span>
          <span data-noi18n>${esc(p.name)}</span></button>`).join("")}</div>
        <div class="row" id="tb_undo" style="display:none;margin-top:10px"><button type="button" class="btn small" id="tb_undob">↶ Put my colours back</button>
          <span class="sub">Every colour was worked out again from those four.</span></div></div>
      <div class="card" data-h="pairs"><h2>Fonts</h2>
        <div class="row pairs">${QUICK.fonts.map((p, i) => `<button type="button" class="btn small" data-pair="${i}" data-noi18n>${esc(p.name)}</button>`).join("")}</div>
        <div class="form adv" style="margin-top:10px">${FONT_ROLE_LABELS.map(([r, l]) =>
          `<label class="f">${l}<select data-font="${r}">${fontOptions(t.fonts[r], undefined, { clock: r === "clock" || r === "guide_display" })}</select></label>`).join("")}</div></div>
      <div class="card"><h2>Overall look</h2><div class="form">
        <label class="f" data-h="finish">Finish${sel("tb_finish", [["sheen", "Sheen: lit from above, glossy bars, glows"], ["foil", "Foil: metallic accents"], ["glass", "Glass: frosted, with glowing accents"], ["matte", "Matte: depth, no gloss"], ["flat", "Flat: exactly as drawn (retro)"]], t.finish || "sheen")}</label>
        <label class="f" data-h="brand">Station artwork (logo) colour<select id="tb_brand"><option value="">Original white</option><option value="tint">Tinted…</option><option value="text">Text instead of logo (teletext style)</option></select></label>
        <label class="f" id="tb_brandc_l" data-h="brand">Logo tint<input type="color" id="tb_brandc" value="${esc(/^#/.test(t.c.brand || "") ? t.c.brand : "#ffffff")}"></label>
        <label class="check wide" data-h="light"><input type="checkbox" id="tb_light" ${t.light ? "checked" : ""}> Light theme <span class="sub">(dark logo artwork and light panels on the TV page)</span></label>
        <label class="check adv"><input type="checkbox" id="tb_upper" ${t.upper ? "checked" : ""}> ALL CAPS titles</label>
        <label class="check adv"><input type="checkbox" id="tb_glow" ${t.glow ? "checked" : ""}> Neon glow on text</label>
        <label class="check adv"><input type="checkbox" id="tb_shadow" ${t.shadow !== false ? "checked" : ""}> Soft shadows under panels</label>
        ${colorInput("text", "Main text")}${colorInput("muted", "Secondary text")}${colorInput("accent", "Highlight", 1)}
        ${colorInput("accent2", "Second highlight (Up Next banner, selections)", 1)}${colorInput("on_accent", "Text on highlight buttons", 1)}</div></div>
     </div>
     <div class="stack" data-tbp="guide">
      ${picCard("tb_b", "banner", "Header picture", `Your own picture across the top of the guide, behind the logo, the clock and the “Now on” box. A wide picture works best
          (about 1920 × 450); anything else is cropped to fit. Pictures with see-through parts are laid over the header's colours.`, "Blend into the header colour",
        `<label class="f"><span>Show through the “Now on” box: <b id="tb_bthru_v" data-noi18n></b>%</span><input type="range" id="tb_bthru" min="0" max="85"></label>
          <p class="sub wide" style="margin:0">Blending keeps the logo and clock readable over a busy picture. The header decoration (under Style) is drawn on top of the
            picture: it's set to None when you upload one, and you can turn it back on.</p>`)}
      <div class="card"><h2>Style</h2><div class="form">
        <label class="f" data-h="cell">Programme boxes${sel("tb_cell", Object.entries(CELL_LABELS), t.cell)}</label>
        <label class="f" data-h="deco">Header decoration${sel("tb_deco", Object.entries(DECO_LABELS), t.deco)}</label>
        <label class="f adv" data-h="radius">Corner rounding: <span id="tb_radius_v">${t.radius}</span><input type="range" id="tb_radius" min="0" max="30" value="${t.radius}"></label>
        <label class="f adv" data-h="gap">Space between boxes: <span id="tb_gap_v">${t.gap}</span><input type="range" id="tb_gap" min="0" max="12" value="${t.gap}"></label>
        <label class="check adv"><input type="checkbox" id="tb_scan" ${t.body === "scanlines" ? "checked" : ""}> Scanlines over the listings</label>
        <label class="check adv"><input type="checkbox" id="tb_genre" ${t.genre_colors ? "checked" : ""}> Colour boxes by genre (Japanese-listings style)</label></div></div>
      <div class="card"><h2>Colours</h2><div class="form">
        <div class="f wide" data-h="cells"><span class="sub">Programme boxes (they alternate in this order — 1 to 4 colours)</span><div class="row" id="tb_cells"></div></div>
        ${colorInput("bg", "Background")}${colorInput("head1", "Header (top)")}${colorInput("head2", "Header (bottom)")}${colorInput("chan", "Channel column")}
        ${colorInput("timebar", "Time bar")}${colorInput("spot_bg", "Spotlight panel")}
        ${[["chan_text", "Channel names"], ["num", "Channel numbers"], ["filler", "Station-break boxes"], ["cell_border", "Box borders"], ["cell_text", "Programme text"],
          ["timebar_text", "Time bar text"], ["spot_border", "Spotlight border"], ["track", "Progress track"], ["now", "“Now” line"]].map(([k, l]) => colorInput(k, l, 1)).join("")}</div></div>
     </div>
     <div class="stack" data-tbp="slate">
      <p class="sub" style="margin:0">The card a channel shows while it waits for the next show, and when there's nothing to play.</p>
      ${picCard("tb_sb", "slate.pic", "Background picture", "Your own picture behind the cards, filling the screen (1920 × 1080 is ideal). The recap card uses it too.", "Blend into the background colour")}
      <div class="card"><h2>Layout</h2>
        <div class="row" data-h="slate.pos" style="margin-bottom:10px"><span>Where the box sits</span>
          <div class="seg" data-seg="slate.pos"><button type="button" data-v="left">Left</button><button type="button" data-v="center">Middle</button><button type="button" data-v="right">Right</button></div></div>
        <div class="form">${slider("slate.width", "Width of the box", 40, 92)}${slider("slate.panel", "How solid the box is", 0, 100, " adv")}</div>
        <h3>What it shows</h3>
        <div class="row">${check("slate.channel", "Channel logo or name")}${check("slate.episode", "Episode line")}${check("slate.time", "Start time")}${check("slate.mark", "Station artwork in the corner")}</div></div>
      <div class="card"><h2>Wording</h2><div class="form">
        ${words("slate.label", "Heading", "UP NEXT")}${words("slate.starting", "Start-time line", "Starting at {time}")}</div>
        <p class="sub">Leave a box empty for the usual words (in the station's language). <b data-noi18n>{time}</b> is replaced by the start time.</p></div>
      ${partColors("slate")}
     </div>
     <div class="stack" data-tbp="recap">
      <div class="card"><h2>Recap card</h2>
        <p class="sub" style="margin-top:0">A short card between shows that says what was just on, what's next and what follows, then signs off with the channel. Each line arrives after the one before.</p>
        <p class="sub">It looks like the Up Next card (same background, box and colours), so change those on the <b>Up Next card</b> tab.
          Turn it on for each channel that should have it: open the channel, then <b>Bumpers → Recap card</b>.</p></div>
      <div class="card"><h2>Wording</h2><div class="form">
        ${words("recap.was", "Before the show that ended", "That was")}${words("recap.next", "Before the next show", "Up next")}
        ${words("recap.after", "Before the one after that", "After that")}${words("recap.only", "Sign-off", "Only on")}</div>
        <p class="sub">Leave a box empty for the usual words (in the station's language).</p></div>
      <div class="card"><h2>Sign-off</h2>
        <div class="row" data-h="recap.sign" style="margin-bottom:10px"><span>Ends on the channel's</span>
          <div class="seg" data-seg="recap.sign"><button type="button" data-v="both">Logo and name</button><button type="button" data-v="logo">Logo</button><button type="button" data-v="name">Name</button></div></div>
        ${check("recap.center", "Centre the box and its words")}</div>
     </div>
     <div class="stack" data-tbp="weather">
      <p class="sub" style="margin:0">Every screen of a weather channel: current conditions, the forecasts and the radar.</p>
      ${picCard("tb_wb", "weather.pic", "Background picture", "Your own picture behind the weather screens, filling the screen (1920 × 1080 is ideal).", "Blend into the background colour")}
      <div class="card"><h2>Title &amp; layout</h2><div class="form">
        ${words("weather.title", "Title", "Local Weather")}${slider("weather.panel", "How solid the panel is", 30, 100, " adv")}</div>
        <div class="row" style="margin-top:10px">${check("weather.dots", "Dots that show which screen is up")}</div></div>
      ${partColors("weather")}
     </div>
     <div class="stack" data-tbp="pages">
      <p class="sub" style="margin:0">This admin page, the TV page and the remote.</p>
      <div class="card"><h2>Colours</h2><div class="form">
        ${colorInput("page", "Page background")}${colorInput("panel", "Cards")}${colorInput("panel2", "Buttons & raised areas")}${colorInput("line", "Borders")}${colorInput("input", "Text boxes")}</div></div>
      <div class="card"${builtin ? ' style="display:none"' : ""}><h2>Style</h2><div class="form">
        <label class="f">Page style${sel("tb_pstyle", Object.entries(PAGE_STYLE_LABELS), t.page_style)}</label>
        <label class="f">Page background pattern${sel("tb_ppat", Object.entries(PAGE_PATTERN_LABELS), t.page_pattern)}</label></div></div>
      <div class="card"><label class="check"><input type="checkbox" id="tb_live" checked> Try the theme on this page while you work</label>
        <p class="sub">This page is the preview for these: it wears the theme as you change it. Nothing is on air until you save.</p></div>
     </div>
    </div><div class="stack tbprev">
      <div class="card"><div class="row" style="margin-bottom:8px"><h2 style="margin:0">Preview</h2><span class="spacer"></span>
        <div class="seg" id="tb_pk">${TB_KINDS.map(([k, l]) => `<button type="button" data-v="${k}">${l}</button>`).join("")}</div></div>
        <div class="preview pvwrap"><img id="tb_pv" alt=""><div id="tb_hl" hidden></div></div>
        <p class="tbhint" id="tb_hint" aria-live="polite"></p>
        <p class="sub" style="margin-bottom:0">The preview updates a moment after each change. Nothing is on air until you save.</p></div>
    </div></div>`;
    bind();
  }

  const getP = (path) => { const [a, k] = path.split("."); return P[a][k]; };
  const setP = (path, v) => { const [a, k] = path.split("."); P[a][k] = v; };
  const themeColor = (k) => { const el = $(`[data-c="${k}"]`); return el ? el.value : t.c[k]; };
  const drawCells = () => {
    $("#tb_cells").innerHTML = cells.map((c, i) => `<input type="color" data-cell="${i}" value="${c}" style="width:64px">`).join("") +
      (cells.length < 4 ? '<button class="btn small" id="tb_addcell">＋</button>' : "") + (cells.length > 1 ? '<button class="btn small" id="tb_rmcell">−</button>' : "");
    $$("[data-cell]").forEach((x) => (x.oninput = () => { cells[+x.dataset.cell] = x.value; changed(); }));
    if ($("#tb_addcell")) $("#tb_addcell").onclick = () => { cells.push(cells[cells.length - 1]); drawCells(); changed(); };
    if ($("#tb_rmcell")) $("#tb_rmcell").onclick = () => { cells.pop(); drawCells(); changed(); };
  };
  const drawPic = (pfx, b, thru) => {
    const has = !!b.file, el = (x) => $("#" + pfx + x);
    el("img").style.display = el("rm").style.display = has ? "" : "none";
    el("opts").style.display = has ? "" : "none";
    el("up").textContent = T_(has ? "Change the picture…" : "Upload a picture…");
    if (has && el("img").dataset.f !== b.file) { el("img").dataset.f = b.file; el("img").src = "/api/themes/banner/" + b.file; }
    el("fit").value = b.fit;
    BSL.forEach(([id, k]) => { if (el(id)) { el(id).value = b[k]; el(id + "_v").textContent = b[k]; } });
    $$("." + pfx + "pos").forEach((x) => (x.style.display = b.fit === "cover" ? "" : "none"));
  };
  const drawPics = () => PICS.forEach(([pfx, get]) => drawPic(pfx, get()));
  // the parts' own settings: sliders, ticks, words, the left/middle/right buttons, their colours
  const drawParts = () => {
    $$("[data-p]").forEach((x) => { const v = getP(x.dataset.p); if (x.type === "checkbox") x.checked = !!v; else x.value = v; });
    $$("[data-pv]").forEach((x) => (x.textContent = getP(x.dataset.pv)));
    $$("[data-seg]").forEach((s) => s.querySelectorAll("button").forEach((b) => { const on = getP(s.dataset.seg) === b.dataset.v; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); }));
    $$("[data-pc]").forEach((x) => {
      const [a, k] = x.dataset.pc.split("."), own = P[a].colors[k] || "";
      x.value = own || themeColor(x.dataset.src);
      $(`[data-pcx="${x.dataset.pc}"]`).style.visibility = own ? "" : "hidden";
      $(`[data-pcn="${x.dataset.pc}"]`).textContent = own ? "" : T_("(the theme's)");
    });
  };
  const brandVis = () => ($("#tb_brandc_l").style.display = $("#tb_brand").value === "tint" ? "" : "none");
  const quickDraw = () => { const v = { bg: themeColor("bg"), main: cells[0], accent: themeColor("accent"), accent2: themeColor("accent2") }; $$("[data-q]").forEach((x) => (x.value = v[x.dataset.q])); };
  const setColors = (c, light) => {
    $$("[data-c]").forEach((x) => { if (c[x.dataset.c]) x.value = c[x.dataset.c]; });
    cells = [...c.cells]; drawCells();
    if (light !== undefined) $("#tb_light").checked = light;
    drawParts(); changed();
  };
  let qseq = 0;
  const quick = async () => {
    const q = {}; $$("[data-q]").forEach((x) => (q[x.dataset.q] = x.value));
    const my = ++qseq;
    try {
      const r = await api("POST", "themes/derive", q);
      if (my !== qseq || !$("#tb_name")) return;
      if (!undoC) { const c = collect().c; undoC = { c, light: $("#tb_light").checked }; }
      setColors(r.c, r.light);
      $("#tb_undo").style.display = "";
    } catch (e) { toast(e.message, true); }
  };
  const collect = () => {
    const c = {}; $$("[data-c]").forEach((x) => (c[x.dataset.c] = x.value)); c.cells = [...cells];
    const b = $("#tb_brand").value; if (b === "text") c.brand = "text"; else if (b === "tint") c.brand = $("#tb_brandc").value;
    const fonts = {}; $$("[data-font]").forEach((x) => (fonts[x.dataset.font] = x.value));
    return { id: isNew ? "" : t.id, base: t.base, name: $("#tb_name").value.trim(), desc: $("#tb_desc").value.trim(), c, fonts,
      banner: { ...banner }, timebar_gloss: !!t.timebar_gloss,
      slate: { ...P.slate, banner: { ...P.slate.banner }, colors: { ...P.slate.colors } },
      weather: { ...P.weather, banner: { ...P.weather.banner }, colors: { ...P.weather.colors } }, recap: { ...P.recap },
      cell: $("#tb_cell").value, deco: $("#tb_deco").value, radius: +$("#tb_radius").value, gap: +$("#tb_gap").value,
      glow: $("#tb_glow").checked, body: $("#tb_scan").checked ? "scanlines" : "", upper: $("#tb_upper").checked,
      genre_colors: $("#tb_genre").checked, light: $("#tb_light").checked, page_style: $("#tb_pstyle").value, page_pattern: $("#tb_ppat").value,
      finish: $("#tb_finish").value, shadow: $("#tb_shadow").checked };
  };
  const refresh = async () => {
    if (!$("#tb_name")) return;          // left the page meanwhile
    const my = ++seq, spec = collect();
    $("#tb_radius_v").textContent = spec.radius; $("#tb_gap_v").textContent = spec.gap; brandVis();
    try {
      const img = await apiImage(`themes/preview/${pk}.jpg`, spec);
      if (my !== seq) return;
      $("#tb_pv").src = img;
      if ($("#tb_live").checked) {
        const r = await fetch("/api/themes/preview.css", { method: "POST", headers: { "Content-Type": "application/json", "X-Unlock": unlockTok() }, body: JSON.stringify(spec) });
        if (r.ok && my === seq) livecss.textContent = await r.text();
      } else livecss.textContent = "";
    } catch (e) { toast(e.message, true); }
  };
  const changed = () => { dirty = true; clearTimeout(deb); deb = setTimeout(refresh, 450); };
  // which screen the preview shows: it follows the tab, and the buttons above it switch it by hand
  const setKind = (k) => {
    pk = k;
    $("#tb_pk").querySelectorAll("button").forEach((b) => { b.classList.toggle("on", b.dataset.v === k); b.setAttribute("aria-pressed", String(b.dataset.v === k)); });
    $("#tb_hl").hidden = true;
    clearTimeout(deb); refresh();
  };
  const setTab = (k) => {
    tbTab = k;
    $$("[data-tbt]").forEach((b) => { b.classList.toggle("active", b.dataset.tbt === k); b.setAttribute("aria-selected", String(b.dataset.tbt === k)); });
    $$("[data-tbp]").forEach((p) => (p.style.display = p.dataset.tbp === k ? "" : "none"));
    const kind = { guide: "guide", slate: "slate", recap: "recap", weather: "weather" }[k];
    if (kind && kind !== pk) setKind(kind);
    help(null);
    advCards();
  };
  // plain-language help under the preview, and a frame around the part an option changes
  let helpKey = null;
  const help = (el) => {
    const h = el && el.closest && el.closest("[data-h]"), key = h ? h.dataset.h : null, info = key && TB_HELP[key];
    if (el && !info) return;                      // (between options: keep what's showing)
    helpKey = info ? key : null;
    $("#tb_hint").textContent = info ? T_(info[0]) : T_("Point at an option, or click it, to see what it changes.");
    $("#tb_hint").classList.toggle("idle", !info);
    frame();
  };
  const frame = () => {
    const info = helpKey && TB_HELP[helpKey], hl = $("#tb_hl");
    const r = info && info[1] === pk && info[2] ? (typeof info[2] === "function" ? info[2](P) : info[2]) : null;
    hl.hidden = !r;
    if (r) Object.assign(hl.style, { left: r[0] + "%", top: r[1] + "%", width: Math.min(r[2], 100 - r[0]) + "%", height: Math.min(r[3], 100 - r[1]) + "%" });
  };

  function bind() {
    $("#tb_brand").value = t.c.brand === "text" ? "text" : /^#/.test(t.c.brand || "") ? "tint" : "";
    $$("[data-tbt]").forEach((b) => (b.onclick = () => setTab(b.dataset.tbt)));
    $("#tb_pk").querySelectorAll("button").forEach((b) => (b.onclick = () => setKind(b.dataset.v)));
    PICS.forEach(([pfx, get]) => {
      const el = (x) => $("#" + pfx + x);
      el("up").onclick = () => el("file").click();
      el("file").onchange = async () => {
        const f = el("file").files[0]; el("file").value = "";
        if (!f) return;
        el("note").textContent = T_("Uploading…");
        try {
          const r = await api("POST", "themes/banner", undefined, f);
          const first = !get().file;
          get().file = r.file;
          if (first && pfx === "tb_b") $("#tb_deco").value = "none";
          el("note").textContent = `${r.width} × ${r.height}`;
          drawPics(); changed();
        } catch (e) { el("note").textContent = ""; toast(e.message, true); }
      };
      el("rm").onclick = () => { get().file = ""; el("note").textContent = ""; drawPics(); changed(); };
      el("fit").onchange = () => { get().fit = el("fit").value; drawPics(); };
      BSL.forEach(([id, k]) => { if (el(id)) el(id).oninput = () => { get()[k] = +el(id).value; el(id + "_v").textContent = get()[k]; }; });
    });
    $$("[data-p]").forEach((x) => (x.oninput = () => {
      setP(x.dataset.p, x.type === "checkbox" ? x.checked : x.type === "range" ? +x.value : x.value);
      const pv = $(`[data-pv="${x.dataset.p}"]`); if (pv) pv.textContent = x.value;
      frame();
    }));
    $$("[data-seg]").forEach((s) => s.querySelectorAll("button").forEach((b) => (b.onclick = () => { setP(s.dataset.seg, b.dataset.v); drawParts(); frame(); changed(); })));
    $$("[data-pc]").forEach((x) => (x.oninput = () => { const [a, k] = x.dataset.pc.split("."); P[a].colors[k] = x.value; drawParts(); }));
    $$("[data-pcx]").forEach((b) => (b.onclick = () => { const [a, k] = b.dataset.pcx.split("."); P[a].colors[k] = ""; drawParts(); changed(); }));
    $$("[data-c]").forEach((x) => x.addEventListener("input", () => { drawParts(); if (["bg", "accent", "accent2"].includes(x.dataset.c)) quickDraw(); }));
    $$("[data-q]").forEach((x) => (x.oninput = (e) => { e.stopPropagation(); quick(); }));
    $$("[data-pal]").forEach((b) => (b.onclick = () => { const p = QUICK.palettes[+b.dataset.pal]; $$("[data-q]").forEach((x) => (x.value = p[x.dataset.q])); quick(); }));
    $$("[data-pair]").forEach((b) => (b.onclick = () => {
      const f = QUICK.fonts[+b.dataset.pair].fonts;
      $$("[data-font]").forEach((x) => { if ([...x.options].some((o) => o.value === f[x.dataset.font])) x.value = f[x.dataset.font]; });
      $$("[data-pair]").forEach((o) => o.classList.toggle("primary", o === b)); changed();
    }));
    $("#tb_undob").onclick = () => { if (!undoC) return; const u = undoC; undoC = null; $("#tb_undo").style.display = "none"; setColors(u.c, u.light); quickDraw(); };
    const ed = $(".editor");
    ["input", "change"].forEach((ev) => ed.addEventListener(ev, (e) => { if (!/^tb_(base|live|.*file)$/.test(e.target.id) && !e.target.dataset.q) changed(); }));
    ed.addEventListener("mouseover", (e) => help(e.target));
    ed.addEventListener("focusin", (e) => help(e.target));
    $("#tb_live").onchange = () => { clearTimeout(deb); refresh(); };
    $("#tb_base").onchange = async () => {
      const b = $("#tb_base").value; if (!b) return;
      if (!confirm("Replace every setting below with that theme's? (The name stays.)")) { $("#tb_base").value = ""; return; }
      const name = $("#tb_name").value, desc = $("#tb_desc").value;
      const n = await api("GET", `themes/${b}/spec`);
      t = { ...n, id: t.id, name, desc, builtin: t.builtin, base: builtin ? t.base : n.base }; skipRoute = false;
      undoC = null; build(); advSetup(); changed();
    };
    $("#tb_save").onclick = () => save(false);
    $("#tb_use").onclick = () => save(true);
    if ($("#tb_export")) $("#tb_export").onclick = (e) => { if (dirty && !confirm("The file holds the theme as it was last saved, without the changes on this page. Export anyway?")) e.preventDefault(); };
    if ($("#tb_reset")) $("#tb_reset").onclick = async () => {
      if (!confirm(`Put “${info.name}” back to how it came? Your changes to it are thrown away.`)) return;
      try { await api("POST", `themes/${t.id}/reset`); dirty = false; THEMES = null; livecss.remove(); $("#themecss").href = `/theme.css?v=${Date.now()}`; toast("Back to the original"); location.hash = "#/appearance"; }
      catch (e) { toast(e.message, true); }
    };
    if ($("#tb_delete")) $("#tb_delete").onclick = async () => {
      if (!confirm(`Delete “${t.name}”? Channels using it go back to the station theme.`)) return;
      try { await api("DELETE", "themes/custom/" + t.id); dirty = false; livecss.remove(); $("#themecss").href = `/theme.css?v=${Date.now()}`; location.hash = "#/appearance"; }
      catch (e) { toast(e.message, true); }
    };
    drawCells(); drawPics(); drawParts(); quickDraw(); brandVis();
    $("#tb_pk").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === pk));
    setTab(TB_TABS.some(([k]) => k === tbTab) ? tbTab : "start");
    refresh();
  }
  const save = async (use) => {
    try {
      const spec = await api("POST", "themes/custom", Object.assign(collect(), { use }));
      dirty = false; THEMES = null; livecss.remove(); clearTimeout(deb); seq++;
      toast(use ? `“${spec.name}” saved and on the air` : `“${spec.name}” saved`);
      $("#themecss").href = `/theme.css?v=${Date.now()}`;
      const to = use ? "#/appearance" : "#/theme/" + spec.id;
      if (location.hash === to) route(); else location.hash = to;
    } catch (e) { toast(e.message, true); }
  };
  leaveGuard = (silent) => {
    if (dirty && (silent || !confirm("Leave without saving this theme?"))) return false;
    livecss.remove(); clearTimeout(deb); seq++; return true;
  };
  build();
}

// --------------------------------------------------------------------------- settings
// --------------------------------------------------------------------------- profiles ("Who's watching?")
const GUIDE_LISTING = [["auto", "Automatic (music channels in blocks)"], ["programs", "Each program"], ["block", "One block per half hour (or hour)"], ["hidden", "Hidden from the guide"]];
const LOCK_NAMES = { none: "No lock", pin: "PIN", password: "Password" };
async function showProfiles() {
  const [d, chans] = await Promise.all([api("GET", "profiles"), api("GET", "channels")]);
  chans.sort((a, b) => a.number - b.number);
  const s = d.settings;
  const badge = (p) => [p.kind === "kids" ? `<span class="badge kids">🧸 Kids</span>` : p.kind === "guest" ? `<span class="badge">Guest</span>` : "",
    p.kind !== "guest" && p.lock !== "none" ? `<span class="badge">🔒 ${LOCK_NAMES[p.lock]}</span>` : "",
    p.kind === "guest" && !p.enabled ? `<span class="badge off">Off</span>` : "",
    p.by === "tv" ? `<span class="badge" title="Someone added this profile from a TV">Added on a TV</span>` : ""].join(" ");
  const seen = (p) => {
    const can = chans.filter((c) => !(p.hidden || []).includes(c.id) && (p.kind !== "kids" || c.kids));
    return can.length === chans.length ? "Sees every channel" : `Sees ${can.length} of ${chans.length} channels`;
  };
  view.innerHTML = `<h1>Profiles</h1><div class="stack pagestack">
  <div class="card"><h2>Who's watching?</h2>
    <div class="stack" style="gap:10px">
      <label class="check"><input type="checkbox" id="pf-enabled" ${s.enabled ? "checked" : ""}> Show <b>Who's watching?</b> on the TV page and in the TV app</label>
      <label class="check${s.ask_each_time === false ? "" : " adv"}"><input type="checkbox" id="pf-ask" ${s.ask_each_time ? "checked" : ""}> Ask every time the TV is turned on (otherwise each TV remembers who was watching)</label>
      <label class="check${s.allow_create === false ? "" : " adv"}"><input type="checkbox" id="pf-create" ${s.allow_create ? "checked" : ""}> Let people add their own profiles from the TV</label>
    </div>
    <p class="sub">Each profile has its own picture, an optional PIN or password, and its own list of channels. A <b>Kids</b> profile only shows
      channels marked as Kids channels, and its code (if it has one) is asked to <i>leave</i> it, so a TV left on Kids stays on Kids.
      Profiles apply to the TV page and the TV app. Jellyfin, Plex and IPTV apps aren't affected.</p></div>

  <div class="card"><div class="row"><h2 style="margin:0">Profiles</h2><span class="spacer"></span><button class="btn primary" id="pf-add">+ Add profile</button></div>
    <div class="ptiles">${d.profiles.map((p) => `<div class="ptile-a ${p.kind === "guest" && !p.enabled ? "off" : ""}">
      <img src="${esc(p.avatar_url)}" alt=""><div class="info"><b>${nm(p.name)}</b><div class="row" style="gap:6px">${badge(p)}</div>
      <span class="sub">${esc(seen(p))}</span></div>
      <button class="btn small" data-pedit="${esc(p.id)}">Edit</button></div>`).join("")}</div></div>

  <div class="card adv"><div class="row"><h2 style="margin:0">Pictures to choose from</h2><span class="spacer"></span>
      <label class="btn">Upload a picture<input type="file" id="pf-gal" accept="image/*" hidden></label></div>
    <p class="sub">Everyone picks from these when they set up a profile. Pictures you upload are added after the built-in ones.</p>
    <div class="avlist">${d.gallery.map((g) => `<span class="avitem"><img src="${esc(g.url)}" alt="">${g.uploaded ? `<button title="Remove" data-gdel="${esc(g.ref.slice(2))}">×</button>` : ""}</span>`).join("")}</div></div>
  </div>`;
  const setting = (id, key) => ($(id).onchange = async (e) => {
    try { await api("PUT", "profiles/settings", { [key]: e.target.checked }); toast("Saved"); } catch (err) { toast(err.message, true); }
  });
  setting("#pf-enabled", "enabled"); setting("#pf-ask", "ask_each_time"); setting("#pf-create", "allow_create");
  $("#pf-add").onclick = () => profileDialog(null, d, chans);
  $$("[data-pedit]").forEach((b) => (b.onclick = () => profileDialog(d.profiles.find((p) => p.id === b.dataset.pedit), d, chans)));
  $("#pf-gal").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { await api("POST", "profiles/gallery", undefined, f); toast("Picture added"); showProfiles(); } catch (err) { toast(err.message, true); }
  };
  $$("[data-gdel]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Remove this picture from the list? Profiles already using it keep it.")) return;
    try { await api("DELETE", "profiles/gallery/" + b.dataset.gdel); showProfiles(); } catch (err) { toast(err.message, true); }
  }));
}
function profileDialog(p, d, chans) {
  const isNew = !p, guest = p && p.kind === "guest";
  const st = { avatar: p ? p.avatar : "a:" + (1 + Math.floor(Math.random() * (d.avatar_count - 1))), file: null, kind: p ? p.kind : "regular",
    lock: p ? p.lock : "none", hidden: new Set(p ? p.hidden : []) };
  const gallery = [{ ref: "a:0", url: "/avatars/a0.svg" }, ...d.gallery];
  if (p && p.avatar.startsWith("u:") && !gallery.some((g) => g.ref === p.avatar)) gallery.unshift({ ref: p.avatar, url: p.avatar_url });
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  wrap.innerHTML = `<div class="card modal" style="width:min(720px,96vw)"><h2>${isNew ? "Add a profile" : `Edit ${esc(p.name)}`}</h2>
    <div class="form">
      <label class="f">Name<input type="text" id="pd-name" maxlength="24" value="${esc(p ? p.name : "")}"></label>
      ${guest ? `<label class="check" style="align-self:end"><input type="checkbox" id="pd-enabled" ${p.enabled ? "checked" : ""}> Offer a Guest profile (no PIN or password)</label>`
      : `<label class="f">Type<select id="pd-kind"><option value="regular">Everyone</option><option value="kids" ${st.kind === "kids" ? "selected" : ""}>Kids — only Kids channels</option></select></label>`}
      <div class="f wide">Picture<div class="avlist pick">${gallery.map((g) => `<button type="button" class="avitem ${g.ref === st.avatar ? "on" : ""}" data-av="${esc(g.ref)}"><img src="${esc(g.url)}" alt=""></button>`).join("")}
        <label class="avitem up" title="Upload a picture for this profile">＋<input type="file" id="pd-file" accept="image/*" hidden></label></div></div>
      ${guest ? "" : `<label class="f"><span id="pd-locklabel">Lock</span><select id="pd-lock">${Object.entries(LOCK_NAMES).map(([k, v]) => `<option value="${k}" ${st.lock === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="f" id="pd-codewrap">New code<input type="password" id="pd-code" autocomplete="new-password"></label>`}
      <div class="f wide"><span>Channels this profile can see <span class="sub" id="pd-count"></span></span>
        <div class="row" style="gap:6px;margin:4px 0"><button type="button" class="btn small" id="pd-all">Show all</button><button type="button" class="btn small" id="pd-none">Hide all</button></div>
        <div class="chgrid" id="pd-chans"></div></div>
    </div>
    <p class="sub" id="pd-err" style="color:var(--red);min-height:18px"></p>
    <div class="row">${!isNew && !guest ? `<button class="btn danger" id="pd-del">Delete</button>` : ""}
      ${!isNew ? `<button class="btn" id="pd-out" title="Every TV signed in to this profile goes back to Who's watching?">Sign out on all TVs</button>` : ""}
      <span class="spacer"></span><button class="btn" id="pd-cancel">Cancel</button><button class="btn primary" id="pd-save">${isNew ? "Add profile" : "Save"}</button></div></div>`;
  document.body.appendChild(wrap);
  const close = () => wrap.remove();
  wrap.onclick = (e) => { if (e.target === wrap) close(); };
  $("#pd-cancel", wrap).onclick = close;
  const drawChans = () => {
    const kids = st.kind === "kids";
    $("#pd-chans", wrap).innerHTML = chans.map((c) => {
      const blocked = kids && !c.kids;
      return `<label class="check chk ${blocked ? "dis" : ""}" title="${blocked ? "Not a Kids channel" : ""}"><input type="checkbox" data-ch="${esc(c.id)}" ${blocked ? "disabled" : st.hidden.has(c.id) ? "" : "checked"}>
        <img src="${esc(c.logo_url)}" alt=""><span><b>${esc(c.number)}</b> ${nm(c.name)}${blocked ? ' <span class="sub">· not Kids</span>' : ""}</span></label>`;
    }).join("");
    const n = chans.filter((c) => !st.hidden.has(c.id) && (!kids || c.kids)).length;
    $("#pd-count", wrap).textContent = `· ${n} of ${chans.length}`;
    $$("[data-ch]", wrap).forEach((cb) => (cb.onchange = () => { cb.checked ? st.hidden.delete(cb.dataset.ch) : st.hidden.add(cb.dataset.ch); drawChans(); }));
  };
  const drawLock = () => {
    if (guest) return;
    $("#pd-locklabel", wrap).textContent = st.kind === "kids" ? "Code to leave this profile" : "Lock";
    $("#pd-codewrap", wrap).style.display = st.lock === "none" ? "none" : "";
    const keeping = p && p.has_code && p.lock === st.lock;
    $("#pd-codewrap", wrap).firstChild.textContent = st.lock === "pin" ? "PIN (4–8 digits)" : "Password";
    $("#pd-code", wrap).placeholder = keeping ? "Leave empty to keep the current one" : "";
    $("#pd-code", wrap).inputMode = st.lock === "pin" ? "numeric" : "text";
  };
  drawChans(); drawLock();
  if (!guest) {
    $("#pd-kind", wrap).onchange = (e) => { st.kind = e.target.value; drawChans(); drawLock(); };
    $("#pd-lock", wrap).onchange = (e) => { st.lock = e.target.value; drawLock(); };
  }
  $("#pd-all", wrap).onclick = () => { st.hidden.clear(); drawChans(); };
  $("#pd-none", wrap).onclick = () => { chans.forEach((c) => st.hidden.add(c.id)); drawChans(); };
  $$("[data-av]", wrap).forEach((b) => (b.onclick = () => {
    st.avatar = b.dataset.av; st.file = null;
    $$(".avitem", wrap).forEach((x) => x.classList.toggle("on", x === b));
  }));
  $("#pd-file", wrap).onchange = (e) => {
    const f = e.target.files[0]; if (!f) return;
    st.file = f;
    const lab = e.target.closest("label");
    lab.style.backgroundImage = `url(${URL.createObjectURL(f)})`; lab.classList.add("has");
    $$(".avitem", wrap).forEach((x) => x.classList.toggle("on", x === lab));
  };
  $("#pd-save", wrap).onclick = async () => {
    const body = { name: $("#pd-name", wrap).value.trim(), hidden: [...st.hidden] };
    if (!st.file) body.avatar = st.avatar;
    if (guest) body.enabled = $("#pd-enabled", wrap).checked;
    else {
      body.kind = st.kind; body.lock = st.lock;
      const code = $("#pd-code", wrap).value;
      if (st.lock !== "none" && code) body.code = code;
    }
    try {
      let res = isNew ? await api("POST", "profiles", body) : await api("PUT", "profiles/" + p.id, body);
      if (st.file) {
        const id = isNew ? res.profiles[res.profiles.length - 1].id : p.id;
        try { await api("POST", `profiles/${id}/avatar`, undefined, st.file); } catch (e) { toast("The picture didn't upload: " + e.message, true); }
      }
      close(); toast(isNew ? "Profile added" : "Saved"); showProfiles();
    } catch (e) { $("#pd-err", wrap).textContent = e.message; }
  };
  if ($("#pd-del", wrap)) $("#pd-del", wrap).onclick = async () => {
    if (!confirm(`Delete the profile ${p.name}? Any TV using it goes back to Who's watching?`)) return;
    try { await api("DELETE", "profiles/" + p.id); close(); toast("Profile deleted"); showProfiles(); } catch (e) { toast(e.message, true); }
  };
  if ($("#pd-out", wrap)) $("#pd-out", wrap).onclick = async () => {
    try { await api("POST", `profiles/${p.id}/signout`); toast(`Signed ${p.name} out on every TV`); } catch (e) { toast(e.message, true); }
  };
  $("#pd-name", wrap).focus();
}

async function showSettings(arg) {
  const [s, st, chans] = await Promise.all([api("GET", "settings"), loadStatus(), api("GET", "channels").catch(() => []), loadDefs()]);
  const S = (...keys) => advAt(s, DEFS.settings, keys);
  const enc = [["libx264", "CPU (libx264) — works everywhere"], ["h264_nvenc", "NVIDIA (NVENC) — Windows / Linux"],
    ["h264_vaapi", "AMD or Intel graphics — Linux (VAAPI)"], ["h264_amf", "AMD (AMF) — Windows"], ["h264_qsv", "Intel Quick Sync (QSV)"],
    ["h264_videotoolbox", "Apple VideoToolbox — Mac"]];
  const maps = (s.path_mappings || []).map((m) => `${m.from} => ${m.to}`).join("\n");
  view.innerHTML = `<h1>Settings</h1><div class="stack pagestack">
  <div class="card" id="folders"><h2>Folders</h2>
    <p class="sub" style="margin-top:0">Play video files straight from folders, with no media server. A folder can be on this computer, a network share
      (<code>\\\\nas\\media\\TV</code> on Windows; on Linux or macOS, mount the share and use the mounted folder) or a web server's file listing
      (<code>http://nas:8080/videos/</code>). Shows are recognised from their folder and file names, like <code>TV/Show Name/Season 1/Show Name - S01E02 - Title.mkv</code>;
      Kodi <code>.nfo</code> files, <code>poster.jpg</code> / <code>fanart.jpg</code> pictures and <code>.srt</code> subtitles next to the videos are used when they're there.</p>
    <div id="fo_list" class="stack" style="gap:12px"></div>
    <div class="row" style="margin-top:12px"><button class="btn" id="fo_add" type="button">${ic("plus")} Add a folder</button>
      <span class="sub">Click Save to keep changes; new and changed folders are read right away.</span></div></div>

  <div class="card" id="servers"><h2>Media servers</h2>
    <p class="sub" style="margin-top:0">Optional: folders and YouTube work without one. Connect one or more; each channel source says where it comes from, so a channel can mix shows from Jellyfin, Emby, Plex, folders and YouTube.</p>
    <h3>Jellyfin</h3><div class="form">
    <label class="f">Jellyfin URL<input type="url" id="jellyfin_url" value="${esc(s.jellyfin_url)}" placeholder="http://192.168.1.10:8096"></label>
    <label class="f">API key<input type="password" id="jellyfin_api_key" value="${esc(s.jellyfin_api_key)}" placeholder="Dashboard → API Keys → +"></label>
    <label class="f${S("jellyfin_user_id")}">Browse library as user<select id="jellyfin_user_id"><option value="">First administrator</option>
      ${s.jellyfin_user_id ? `<option value="${esc(s.jellyfin_user_id)}" selected>${esc(s.jellyfin_user_id)}</option>` : ""}</select></label>
    <div class="row wide"><button class="btn" id="test" data-test="jellyfin">Test connection</button><span id="testres" class="sub"></span></div>
  </div><p class="sub">Create the key in Jellyfin: <b>Dashboard → API Keys → +</b>. Picking a user applies that user's parental controls and library access to every channel.</p>
    <h3>Emby</h3><div class="form">
    <label class="f">Emby URL<input type="url" id="emby_url" value="${esc(s.emby_url || "")}" placeholder="http://192.168.1.10:8096"></label>
    <label class="f">API key<input type="password" id="emby_api_key" value="${esc(s.emby_api_key || "")}" placeholder="Settings → Advanced → API Keys"></label>
    <label class="f${S("emby_user_id")}">Browse library as user<select id="emby_user_id"><option value="">First administrator</option>
      ${s.emby_user_id ? `<option value="${esc(s.emby_user_id)}" selected>${esc(s.emby_user_id)}</option>` : ""}</select></label>
    <div class="row wide"><button class="btn" data-test="emby">Test connection</button><span id="testres_emby" class="sub"></span></div>
  </div><p class="sub">Create the key in Emby: <b>Settings → Advanced → API Keys → New API Key</b>.</p>
    <h3>Plex</h3><div class="form">
    <label class="f">Plex URL<input type="url" id="plex_url" value="${esc(s.plex_url || "")}" placeholder="http://192.168.1.10:32400"></label>
    <label class="f">Plex token<input type="password" id="plex_token" value="${esc(s.plex_token || "")}" placeholder="X-Plex-Token"></label>
    <div class="row wide"><button class="btn" data-test="plex">Test connection</button><span id="testres_plex" class="sub"></span></div>
  </div><p class="sub">The token: in Plex Web, open any movie or episode, then <b>⋯ → Get Info → View XML</b>. The address that opens ends in
    <code>X-Plex-Token=…</code>; copy what comes after the <code>=</code>. Libraries are read as the account that token belongs to.</p></div>

  <div class="card"><h2>Station</h2><div class="form">
    <p class="sub wide" style="margin:0">Station name and logos: <a href="#/appearance">Appearance → Branding</a>.</p>
    <label class="f">Language on the channels<select id="language" data-noi18n>${Object.entries(I18N.langs).map(([k, n]) =>
      `<option value="${k}" ${(s.language || "en") === k ? "selected" : ""}>${n}</option>`).join("")}</select>
      <span class="sub">What the guide and weather channels, Up Next and other on-screen text are written in. Each device chooses its own language for these pages (the menu at the bottom left).</span></label>
    <label class="f${S("public_url")}">Address Jellyfin uses to reach this app<input type="url" id="public_url" value="${esc(s.public_url)}" placeholder="auto: ${esc(st?.base_url || "")}"></label>
    <label class="f">Admin password (optional)<input type="password" id="admin_password" value="${esc(s.admin_password)}" placeholder="none"></label>
    <label class="f${S("schedule_days")}">Days of schedule to plan ahead<input type="number" id="schedule_days" min="1" max="14" value="${s.schedule_days}"></label>
    <label class="f${S("epg_hours")}">Guide data hours (XMLTV)<input type="number" id="epg_hours" min="6" max="168" value="${s.epg_hours}"></label>
    <label class="f${S("library_refresh_hours")}">Re-scan libraries every (hours)<input type="number" id="library_refresh_hours" min="1" value="${s.library_refresh_hours}"></label>
    <label class="f${S("idle_timeout_seconds")}">Stop a channel after nobody watches for (s)<input type="number" id="idle_timeout_seconds" min="5" value="${s.idle_timeout_seconds}"></label>
  </div></div>

  <div class="card" id="video"><h2>Video</h2><div class="form">
    <label class="f">Resolution<select id="resolution">${["854x480", "1280x720", "1920x1080", "2560x1440", "3840x2160"].map((r) => `<option value="${r}" ${s.resolution === r ? "selected" : ""}>${RES_NAMES[r] || r}</option>`).join("")}</select>
      <span class="sub">Every channel uses this unless it has its own (channel → Appearance → Picture quality).</span></label>
    <label class="f${S("auto_resolution_max")}">Biggest picture “Auto” may choose<select id="auto_resolution_max">${["1280x720", "1920x1080", "2560x1440", "3840x2160"].map((r) => `<option value="${r}" ${(s.auto_resolution_max || "1920x1080") === r ? "selected" : ""}>${RES_NAMES[r]}</option>`).join("")}</select>
      <span class="sub">For channels whose resolution is set to Auto. Raise it to 4K once you know this computer keeps up.</span></label>
    <label class="f${S("framerate")}">Frame rate<select id="framerate">${[24, 25, 30, 50, 60].map((r) => `<option ${+s.framerate === r ? "selected" : ""}>${r}</option>`).join("")}</select></label>
    <label class="f">Encoder<select id="video_encoder">${enc.map(([v, l]) => `<option value="${v}" ${s.video_encoder === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="f${S("encoder_preset")}">Speed preset<select id="encoder_preset">${["ultrafast", "superfast", "veryfast", "faster", "fast", "medium"].map((p) => `<option ${s.encoder_preset === p ? "selected" : ""}>${p}</option>`).join("")}</select>
      <span class="sub" id="preset_note"></span></label>
    <label class="f${S("video_bitrate_kbps")}">Video bitrate (kbps)<input type="number" id="video_bitrate_kbps" min="500" value="${s.video_bitrate_kbps}"></label>
    <label class="f${S("audio_bitrate_kbps")}">Audio bitrate (kbps)<input type="number" id="audio_bitrate_kbps" min="64" value="${s.audio_bitrate_kbps}"></label>
    <label class="check wide${S("hw_decode")}" id="hwdec_wrap"><input type="checkbox" id="hw_decode" ${s.hw_decode ? "checked" : ""}> Decode the video on the graphics card too
      <span class="sub">(leaves the processor free for more channels; checked when channels start, and skipped if the card can't)</span></label>
    <label class="f${S("vaapi_device")}" id="vaapi_wrap">Graphics device (Linux VAAPI)<select id="vaapi_device"><option value="">Automatic (AMD first)</option>
      ${s.vaapi_device ? `<option value="${esc(s.vaapi_device)}" selected>${esc(s.vaapi_device)}</option>` : ""}</select></label>
    <div class="wide tunebox"><div class="row" style="gap:10px;flex-wrap:wrap;align-items:flex-end">
        <button class="btn primary small" id="tune_go" type="button">⚡ Tune for this computer</button>
        <label class="f" style="margin:0">Channels watched at the same time<input type="number" id="tune_n" min="1" max="12" value="2" style="width:90px" data-nodirty></label>
        <span class="sub" style="flex:1;min-width:220px">Tests every encoder here at 720p and 1080p (two to four minutes), then suggests the
          encoder, speed preset, resolution and bitrate that look best while keeping up. Best run while nobody's watching.</span></div>
      <div id="tune_res"></div></div>
    <div class="wide row adv" style="gap:8px"><button class="btn small" id="enc_find" type="button">🔍 Find encoders that work here</button>
      <span class="sub">Only checks which graphics-card encoders start (a few seconds each).</span></div>
    <div class="wide" id="enc_res"></div>
    <label class="check${S("deinterlace")}"><input type="checkbox" id="deinterlace" ${s.deinterlace ? "checked" : ""}> Deinterlace old TV recordings</label>
    <label class="check${S("tonemap_hdr")}"><input type="checkbox" id="tonemap_hdr" ${s.tonemap_hdr ? "checked" : ""}> Convert HDR to SDR</label>
  </div>${st?.encoder?.problem ? `<div class="warnbox" style="margin-top:12px"><b>⚠ ${esc((enc.find(([v]) => v === st.encoder.wanted) || [0, st.encoder.wanted])[1])}
    can't start on this computer</b>, so channels are using the CPU (libx264) instead.<br><span class="sub">${esc(st.encoder.problem)}</span><br>
    Pick an encoder this computer has (for example CPU, or VAAPI for Intel/AMD graphics on Linux) and save. A backup restored from another
    computer keeps that computer's encoder.</div>` : ""}<p class="sub">Each channel that someone is watching uses one encoder. A modern CPU handles a few 720p channels; use your GPU for more.</p></div>

  <div class="card${S("media_access", "path_mappings", "ffmpeg_path", "font_path", "font_bold_path", "cjk_font_path")}" id="tools"><h2>Media access &amp; tools</h2><div class="form">
    <label class="f">How to read media<select id="media_access"><option value="stream">Stream from the media server (works anywhere)</option>
      <option value="direct" ${s.media_access === "direct" ? "selected" : ""}>Read files directly (same machine / shared drive — faster)</option></select></label>
    <label class="f wide">Path mappings for direct mode, one per line: <code>media server path =&gt; local path</code>
      <textarea id="path_mappings" rows="3" placeholder="/media => \\\\NAS\\media">${esc(maps)}</textarea></label>
    <label class="f">ffmpeg path<input type="text" id="ffmpeg_path" value="${esc(s.ffmpeg_path)}" placeholder="auto"></label>
    <label class="f">Font<input type="text" id="font_path" value="${esc(s.font_path)}" placeholder="auto"></label>
    <label class="f">Bold font<input type="text" id="font_bold_path" value="${esc(s.font_bold_path)}" placeholder="auto"></label>
    <label class="f">Japanese/CJK font<input type="text" id="cjk_font_path" value="${esc(s.cjk_font_path)}" placeholder="auto"></label>
  </div>
  <div class="kv" style="margin-top:14px"><span class="muted">ffmpeg in use</span><span><code>${esc(st?.ffmpeg?.path)}</code> ${st?.ffmpeg?.version ? "✅ " + esc(st.ffmpeg.version.slice(0, 60)) : "❌ not found — install it or point to Jellyfin's ffmpeg"}</span>
    <span class="muted">Fonts</span><span>${Object.entries(st?.fonts || {}).map(([k, v]) => `${k}: <code>${esc(v || "not found")}</code>`).join(" ")}</span></div></div>
  <div class="card"><h2>🔒 Channel lock (kids mode)</h2>
    <label class="check"><input type="checkbox" id="lock_enabled" ${s.lock_enabled ? "checked" : ""}> Lock every channel that isn't marked as a Kids channel</label>
    <div class="form" style="margin-top:12px">
      <label class="f">${s.lock_has_code ? "Change lock code" : "Lock code"} (4–8 digits)<input type="password" inputmode="numeric" id="lock_new_code" autocomplete="new-password" placeholder="${s.lock_has_code ? "leave blank to keep" : "e.g. 4321"}"></label>
      <label class="f">Repeat the code<input type="password" inputmode="numeric" id="lock_new_code2" autocomplete="new-password"></label>
      <label class="f${S("lock_unlock_minutes")}">One code entry unlocks a device for (minutes)<input type="number" id="lock_unlock_minutes" min="1" max="1440" value="${s.lock_unlock_minutes || 60}"></label>
      <label class="check wide${S("lock_hide_in_jellyfin")}"><input type="checkbox" id="lock_hide_in_jellyfin" ${s.lock_hide_in_jellyfin ? "checked" : ""}> Also hide locked channels from Jellyfin
        <span class="sub">(Jellyfin can't ask for a code; otherwise it shows every channel. Refresh Jellyfin's guide after changing this.)</span></label>
    </div>
    <p class="sub">Mark kids channels with the 🧸 switch in each channel's settings. With the lock on, the TV page and the phone remote ask for the code
      before playing or casting any other channel, and changing settings here needs the code too (unless you've set an admin password).</p></div>
  <div class="card"><h2>⏭ Skip button (TV page, TV app and phone remote)</h2><div class="form">
    <label class="f">Viewers can skip what's on<select id="skip_mode">${[["unlimited", "As often as they like"], ["limited", "A limited number of times"], ["off", "No (hide the Skip button)"]]
      .map(([v, l]) => `<option value="${v}" ${(s.skip_mode || "unlimited") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="f skiplim">Skips allowed<input type="number" id="skip_limit" min="1" max="99" value="${s.skip_limit || 3}"></label>
    <label class="f skiplim">…in any stretch of (hours)<input type="number" id="skip_hours" min="0.25" max="168" step="0.25" value="${s.skip_hours || 1}"></label>
    <label class="check wide skiplim"><input type="checkbox" id="skip_per_profile" ${s.skip_per_profile !== false ? "checked" : ""}> With profiles on, each profile gets its own skips (otherwise everyone shares them)</label>
  </div><p class="sub">Skip ends the show that's on (or cuts an ad or bumper short) and starts the next one, like <b>⏭ Skip what's on</b> in a channel's
    settings. A skip that's been used frees up again that many hours later. Skipping from this admin page never counts.</p></div>
  <div class="card${S("stats_for_nerds")}" id="nerds"><h2>🤓 Stats for Nerds</h2><div class="form">
    <label class="check wide"><input type="checkbox" id="stats_for_nerds" ${s.stats_for_nerds ? "checked" : ""}> Show Stats for Nerds in the menu bar of the TV page and the TV app</label>
  </div><p class="sub">A see-through box over the picture with the technical side of what's on: where the file is, its container, codecs,
    resolution, bitrate and HDR format, what Bumperline does to it (tone mapping, subtitles, hardware decoding) and what it sends
    (encoder, bitrate, encoding speed), plus what the player sees (dropped frames, buffer, download speed).</p></div>
  <div class="card"><h2>Chromecast</h2><div class="form">
    <label class="f${S("cast_hosts")}">Chromecast IP addresses (optional)<input type="text" id="cast_hosts" value="${esc(s.cast_hosts || "")}" placeholder="192.168.1.50, 192.168.1.51"></label>
    <label class="f${S("cast_hls_format")}">Stream format for Chromecast<select id="cast_hls_format"><option value="fmp4">HLS fMP4 (recommended)</option>
      <option value="ts" ${s.cast_hls_format === "ts" ? "selected" : ""}>HLS MPEG-TS (legacy — older Cast players only)</option></select></label>
    <label class="check wide${S("cast_watchdog")}"><input type="checkbox" id="cast_watchdog" ${s.cast_watchdog !== false ? "checked" : ""}> Restart the stream automatically if a TV's picture freezes or gets stuck loading</label>
  </div><p class="sub">Chromecasts are found automatically on your network. Only add IP addresses if a TV doesn't show up (for example when it's on a different subnet, or Windows Firewall blocks discovery).</p>
  <div id="castdevs" class="sub">Looking for Chromecasts…</div></div>
  <div class="card${s.map_api_key || chans.some((c) => c.type === "weather") ? "" : " adv"}" id="maps"><h2>🌤 Weather maps</h2><div class="form">
    <label class="f">CARTO map key<input type="password" id="map_api_key" value="${esc(s.map_api_key || "")}" placeholder="needed for radar maps" autocomplete="off"></label>
  </div><p class="sub">The street maps under the weather channel's radar come from CARTO, which needs a free key
    (<a href="https://carto.com/basemaps/apikey/" target="_blank" rel="noopener">get one here</a>; leave “website” blank so it works from this server).
    Changes apply at the next radar refresh, within 10 minutes.</p></div>
  <div class="card" id="youtube"><h2>▶ YouTube</h2>
    <p class="sub" style="margin-top:0">Add YouTube videos, playlists and whole channels to any channel: <b>Edit channel → Scheduling → What plays →
      ▶ YouTube link</b>. They never include YouTube's ads.</p>
    <div id="yt_status" class="sub">Checking…</div>
    <h3>Sign in to YouTube (optional)</h3>
    <p class="sub" style="margin-top:0">Needed for age-restricted, members-only and private videos and playlists, for YouTube Premium's higher-quality
      streams, and when YouTube asks to "confirm you're not a bot". It works with a <b>cookies.txt</b> file from a browser that's signed in:
      open a private/incognito window, sign in to youtube.com, export its cookies with a "cookies.txt" browser extension (for example
      <i>Get cookies.txt LOCALLY</i>), then close that window without signing out. The file stays on this server and is only sent to YouTube.</p>
    <div class="row" style="gap:8px;flex-wrap:wrap"><input type="file" id="yt_file" accept=".txt,text/plain" style="display:none">
      <button class="btn" id="yt_up">Upload cookies.txt…</button><button class="btn" id="yt_rm">Remove sign-in</button>
      <button class="btn" id="yt_test">Test playback</button><button class="btn" id="yt_update">Update YouTube support</button></div>
    <div class="sub" id="yt_msg" style="margin-top:6px"></div>
    <h3>🔴 Live alerts</h3>
    <label class="check wide"><input type="checkbox" id="youtube_live_alerts" ${s.youtube_live_alerts !== false ? "checked" : ""}> Tell viewers when the YouTube channel they're watching goes live</label>
    <p class="sub" style="margin-top:2px">While a channel plays a YouTube video, this server checks now and then whether that video's YouTube channel is
      streaming live. If it is, the TV page and the TV app show the stream's title and how long it's been live, with <b>Watch live</b>,
      <b>Open in YouTube</b> and <b>Dismiss</b>. Only checked while someone's watching.</p>
    <div class="form${S("youtube_live_minutes", "youtube_live_dismiss_seconds")}" style="margin-top:6px">
      <label class="f">Check every (minutes)<input type="number" id="youtube_live_minutes" min="2" max="120" value="${s.youtube_live_minutes || 5}"></label>
      <label class="f">The alert goes away after (seconds, 0 = when dismissed)<input type="number" id="youtube_live_dismiss_seconds" min="0" max="600" value="${s.youtube_live_dismiss_seconds ?? 20}"></label>
    </div>
    <div id="ylt_box">
      <div class="form" style="margin-top:6px">
        <label class="f">If nobody presses anything<select id="youtube_live_timeout">
          <option value="video" ${s.youtube_live_timeout !== "remind" ? "selected" : ""}>Don't show it again during this video</option>
          <option value="remind" ${s.youtube_live_timeout === "remind" ? "selected" : ""}>Show it again after a while</option></select></label>
        <label class="f" id="ylt_minbox">Show it again after (minutes)<input type="number" id="youtube_live_remind_minutes" min="1" max="240" value="${s.youtube_live_remind_minutes || 10}"></label>
      </div>
      <p class="sub" style="margin-top:2px">Pressing Dismiss hides that stream for good.</p>
    </div>
    <div class="${S("youtube_relay", "youtube_download_mode", "youtube_download_after_minutes", "youtube_download_lead_minutes", "youtube_cache_dir", "youtube_cache_gb").trim()}"><h3>Smooth playback</h3>
    <label class="check"><input type="checkbox" id="youtube_relay" ${s.youtube_relay !== false ? "checked" : ""}> Stream YouTube through this server</label>
    <p class="sub" style="margin-top:2px">This server fetches the video from YouTube in pieces, like a browser does. When YouTube refuses a piece
      (the "403" that used to skip a video), it gets a fresh address and carries on, so the picture doesn't stop.</p>
    <div class="form" style="margin-top:10px">
      <label class="f wide">Download videos to this server<select id="youtube_download_mode">${[
        ["watching", "When someone keeps watching (recommended)"], ["ahead", "As soon as anyone tunes in (the old way)"], ["off", "Never: always stream"]]
        .map(([v, l]) => `<option value="${v}" ${(s.youtube_download_mode || (s.youtube_download_next === false ? "off" : "watching")) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f yt_w">Download a video after it's been watched for (minutes)<input type="number" id="youtube_download_after_minutes" min="0" max="120" value="${esc(s.youtube_download_after_minutes ?? 10)}"></label>
      <label class="f yt_w">Download the next video this long before it airs (minutes)<input type="number" id="youtube_download_lead_minutes" min="0" max="60" value="${esc(s.youtube_download_lead_minutes ?? 5)}"></label>
      <p class="sub wide" id="yt_mode_note" style="margin:0"></p>
      <label class="f wide yt_dl">Download folder <span class="sub">(blank = the data folder; a fast drive such as an SSD works best)</span>
        <input type="text" id="youtube_cache_dir" value="${esc(s.youtube_cache_dir || "")}" placeholder="e.g. D:\\YouTube or /mnt/ssd/youtube"></label>
      <label class="f yt_dl">Download folder size limit (GB)<input type="number" id="youtube_cache_gb" min="1" max="500" value="${esc(s.youtube_cache_gb ?? 10)}"></label></div>
    <div class="sub" id="yt_stats"></div></div></div>
  <div class="card" id="backups"><h2>🗄 Backup &amp; restore</h2>
    <p class="sub" style="margin-top:0">A backup holds everything you've set up: settings, channels, bumpers, themes, profiles and their pictures,
      logos, branding, fonts, the YouTube sign-in, split commercials and each channel's schedule. Your videos and music stay where they are
      (in Jellyfin and on disk); a backup only points at them.</p>
    <div class="row" style="gap:8px;flex-wrap:wrap">
      <button class="btn primary" id="bk_download">⬇ Download a backup</button>
      <button class="btn" id="bk_save">Save a backup on this server</button>
      <input type="file" id="bk_file" accept=".zip,application/zip" style="display:none"><button class="btn" id="bk_upload">⬆ Restore from a file…</button>
      <label class="check"><input type="checkbox" id="bk_secrets" checked> Include passwords and keys</label></div>
    <p class="sub" id="bk_secrets_note">The media server keys, admin password, map key and YouTube sign-in are in the file: keep it somewhere safe.</p>
    <h3>Automatic backups</h3>
    <div class="form">
      <label class="f">Back up automatically<select id="backup_auto">${[["daily", "Every day"], ["weekly", "Every week"], ["off", "Off"]]
        .map(([v, l]) => `<option value="${v}" ${(s.backup_auto || "daily") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f${S("backup_keep")}">Keep the last<input type="number" id="backup_keep" min="1" max="100" value="${s.backup_keep || 7}"></label>
      <label class="f wide${S("backup_folder")}">Also copy them to this folder (optional: another drive or a NAS share)<input type="text" id="backup_folder" value="${esc(s.backup_folder || "")}" placeholder="e.g. D:\\Backups\\Bumperline or \\\\NAS\\backups"></label>
    </div>
    <h3>Backups on this server</h3>
    <div id="bk_list" class="sub">Loading…</div></div>
  <div class="card" id="updates"><h2>${ic("download")} Updates</h2>
    <div id="up_state" class="sub">Loading…</div>
    <div class="form" style="margin-top:14px">
      <label class="f">When there's a new version<select id="update_mode">${[["notify", "Tell me; I'll install it"], ["auto", "Install it by itself"], ["off", "Don't check"]]
        .map(([v, l]) => `<option value="${v}" ${(s.update_mode || "notify") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f up_auto">Install at<select id="update_hour">${Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${+(s.update_hour ?? 4) === h ? "selected" : ""}>${
        new Date(2000, 0, 1, h).toLocaleTimeString(LOC, { hour: "numeric", minute: "2-digit" })}</option>`).join("")}</select></label>
      <label class="f${S("update_source", "update_repo")}">Which versions<select id="update_source">${[["branch", "Every new version (the main branch)"], ["releases", "Published releases only"]]
        .map(([v, l]) => `<option value="${v}" ${(s.update_source || "branch") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f wide${S("update_source", "update_repo")}">Get updates from (GitHub owner/repo; leave empty for the official project)<input type="text" id="update_repo" value="${esc(s.update_repo || "")}" placeholder="d3isui/bumperline"></label>
    </div>
    <p class="sub up_auto">Updates install at that hour once nobody is watching, then the server restarts (about 10 seconds). A backup of your settings is made first,
      and <b>Roll back</b> puts the previous version back.</p>
    <div class="${S("tvapp_prompt", "tvapp_rebuild").trim()}" data-advn="1"><h3>${ic("tv")} TV app</h3>
    <div id="up_tv" class="sub">Loading…</div></div>
    <label class="check${S("tvapp_prompt")}"><input type="checkbox" id="tvapp_prompt" ${s.tvapp_prompt !== false ? "checked" : ""}> Offer the newer app on the TVs (the TV asks before installing)</label>
    <label class="check${S("tvapp_rebuild")}"><input type="checkbox" id="tvapp_rebuild" ${s.tvapp_rebuild !== false ? "checked" : ""}> Rebuild the app on this computer after an update brings a new version</label>
  </div>
  <div class="card adv" id="maintenance"><h2>🧹 Maintenance</h2>
    <div class="row"><button class="btn danger" id="restart_server">↻ Restart server</button>
      <span class="sub" style="flex:1;min-width:260px">Stops every channel, stream and Chromecast connection and starts the server fresh, like closing and reopening it.
        Takes about 10 seconds. TVs that were casting come back on the same channel; browser viewers reconnect by themselves.</span></div></div>
  <div class="row"><span class="spacer"></span><button class="btn primary" id="save">Save settings</button></div></div>`;
  const yltSync = () => {      // (only matters when the alert goes away by itself)
    $("#ylt_box").style.display = +$("#youtube_live_dismiss_seconds").value > 0 ? "" : "none";
    $("#ylt_minbox").style.display = $("#youtube_live_timeout").value === "remind" ? "" : "none";
  };
  ["youtube_live_dismiss_seconds", "youtube_live_timeout"].forEach((k) => $("#" + k).addEventListener("input", yltSync)); yltSync();
  api("GET", "cast/devices").then((d) => {
    $("#castdevs").innerHTML = !d.available ? "❌ " + esc(d.error) : d.devices.length
      ? "Found: " + d.devices.map((x) => `<b>${esc(x.name)}</b> (${esc(x.model)}, ${esc(x.host)})`).join(", ") + `. TVs will load streams from <code>${esc(d.base_url)}</code>.`
      : `None found yet. TVs will load streams from <code>${esc(d.base_url)}</code> — that address must be reachable from the TV.`;
  }).catch(() => { });

  const ids = ["jellyfin_url", "jellyfin_api_key", "jellyfin_user_id", "emby_url", "emby_api_key", "emby_user_id", "plex_url", "plex_token", "public_url", "admin_password", "schedule_days", "epg_hours",
    "library_refresh_hours", "idle_timeout_seconds", "resolution", "auto_resolution_max", "framerate", "video_encoder", "encoder_preset", "video_bitrate_kbps", "hw_decode",
    "audio_bitrate_kbps", "vaapi_device", "deinterlace", "tonemap_hdr", "media_access", "ffmpeg_path", "font_path", "font_bold_path", "cjk_font_path",
    "cast_hosts", "cast_hls_format", "cast_watchdog", "map_api_key", "lock_enabled", "lock_unlock_minutes", "lock_hide_in_jellyfin", "language",
    "skip_mode", "skip_limit", "skip_hours", "skip_per_profile", "stats_for_nerds", "backup_auto", "backup_keep", "backup_folder",
    "update_mode", "update_hour", "update_repo", "update_source", "tvapp_prompt", "tvapp_rebuild",
    "youtube_live_alerts", "youtube_live_minutes", "youtube_live_dismiss_seconds", "youtube_live_timeout", "youtube_live_remind_minutes", "youtube_relay", "youtube_download_mode", "youtube_download_after_minutes", "youtube_download_lead_minutes", "youtube_cache_dir", "youtube_cache_gb"];
  const nums = new Set(["youtube_live_minutes", "youtube_live_dismiss_seconds", "youtube_live_remind_minutes", "youtube_cache_gb", "youtube_download_after_minutes", "youtube_download_lead_minutes", "update_hour", "backup_keep", "skip_limit", "skip_hours", "lock_unlock_minutes", "schedule_days", "epg_hours", "library_refresh_hours", "idle_timeout_seconds", "framerate", "video_bitrate_kbps", "audio_bitrate_kbps"]);
  const ytMode = () => {
    const m = $("#youtube_download_mode").value;
    $$(".yt_w").forEach((el) => (el.style.display = m === "watching" ? "" : "none"));
    $$(".yt_dl").forEach((el) => (el.style.display = m === "off" ? "none" : ""));
    $("#yt_mode_note").textContent = {
      watching: "A YouTube video streams at first. Once someone has watched it that long, the rest is downloaded and playback moves to the copy on disk as soon as it's ready. While someone is still watching, the next YouTube video is downloaded before it airs. Channels nobody watches, or that someone only flicks past, download nothing.",
      ahead: "As soon as anyone tunes in to a channel, its next YouTube videos are downloaded while the current one plays (even if they only stay a few seconds).",
      off: "Videos always stream from YouTube. Nothing is downloaded." }[m];
  };
  $("#youtube_download_mode").onchange = ytMode; ytMode();
  const skipFields = () => $$(".skiplim").forEach((el) => (el.style.display = $("#skip_mode").value === "limited" ? "" : "none"));
  $("#skip_mode").onchange = skipFields; skipFields();
  const collect = () => {
    const d = {};
    ids.forEach((k) => { const e = $("#" + k); d[k] = e.type === "checkbox" ? e.checked : nums.has(k) ? +e.value : e.value.trim(); });
    d.folders = readFolders();
    d.path_mappings = $("#path_mappings").value.split("\n").map((l) => l.split("=>").map((x) => x.trim())).filter((p) => p.length === 2 && p[0])
      .map(([from, to]) => ({ from, to }));
    return d;
  };
  const test = async (kind = "jellyfin") => {
    const out = $(kind === "jellyfin" ? "#testres" : "#testres_" + kind);
    out.textContent = "Testing…";
    try {
      const r = await api("POST", "settings/test", { ...collect(), server: kind });
      const label = { jellyfin: "Jellyfin", emby: "Emby", plex: "Plex" }[kind];
      out.innerHTML = `✅ Connected to <b>${esc(r.server || label)}</b> (${label} ${esc(r.version || "")}${r.os ? ", " + esc(r.os) : ""})` +
        (r.libraries ? `: ${r.libraries.length} libraries (${esc(r.libraries.join(", "))})` : "") + ". Save to use it.";
      const sel = $(`#${kind}_user_id`);
      if (sel) {
        const cur = sel.value;
        sel.innerHTML = '<option value="">First administrator</option>' + r.users.map((u) => `<option value="${u.id}" ${u.id === cur ? "selected" : ""}>${esc(u.name)}${u.admin ? " (admin)" : ""}</option>`).join("");
      }
    } catch (e) { out.textContent = "❌ " + e.message; }
  };
  $$("[data-test]").forEach((b) => (b.onclick = () => test(b.dataset.test)));
  $("#restart_server").onclick = () => restartServer();
  const upAuto = () => $$(".up_auto").forEach((el) => (el.style.display = $("#update_mode").value === "auto" ? "" : "none"));
  $("#update_mode").addEventListener("change", upAuto); upAuto();
  drawUpdates();
  if (arg && /^[a-z_]+$/.test(arg) && $("#" + arg)) setTimeout(() => {      // a card, or one setting (opened, and pointed at)
    const el = $("#" + arg);
    if (advHidden(el)) advSet(true);
    el.scrollIntoView({ behavior: "smooth", block: el.classList.contains("card") ? "start" : "center" });
    if (!el.classList.contains("card")) { const f = el.closest("label") || el; f.classList.add("pointat"); setTimeout(() => f.classList.remove("pointat"), 2600); el.focus({ preventScroll: true }); }
  }, 50);
  wireBackups();
  wireEncoders(enc);
  // ---- YouTube
  const ytStatus = async () => {
    try {
      const y = await api("GET", "youtube/status");
      const part = (s) => `<span>${s}</span>`;     // one piece each, so each can be translated
      $("#yt_status").innerHTML = part(y.ytdlp ? `✅ yt-dlp ${esc(y.ytdlp)}` : "❌ yt-dlp isn't installed: run start.bat / start.sh again, or click Update YouTube support") +
        " · " + part(y.js_runtime ? `✅ ${esc(y.js_runtime)} (solves YouTube's video checks)` : "⚠ no JavaScript runtime (Deno), so some videos may not play: click Update YouTube support") +
        " · " + part(y.cookies ? "✅ signed in (cookies.txt)" : "not signed in") +
        (y.cookies && y.cookie_trouble_until ? " · " + part(`⚠ YouTube is refusing videos looked up with your cookies file, so it's being skipped until ${esc(new Date(y.cookie_trouble_until * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }))} (it's still used for videos that need it). If this keeps happening, upload a freshly exported cookies.txt.`) : "") +
        (y.update.running ? " · <span class='spin'></span> " + part("updating…") : y.update.message ? " · " + part(`last update: ${esc(y.update.message)}`) : "");
      $("#yt_rm").style.display = y.cookies ? "" : "none";
      const r = y.relay || {}, dl = y.downloads || {};
      $("#yt_stats").textContent = `Since the server started: ${r.pieces || 0} pieces relayed, ${r.refused || 0} refused by YouTube, ` +
        `${r.recovered || 0} recovered, ${r.failed || 0} given up. Download folder: ${dl.folder_mb || 0} MB` +
        (dl.folder ? ` in ${dl.folder}` : "") + (dl.free_gb != null ? ` (${dl.free_gb} GB free)` : "") + (dl.folder_error ? ` (⚠ ${dl.folder_error})` : "") +
        (dl.downloading ? `, downloading ${dl.downloading}` : "") + (dl.queued ? ` (${dl.queued} waiting)` : "") + ".";
      if (y.update.running) setTimeout(ytStatus, 3000);
    } catch (e) { $("#yt_status").textContent = e.message; }
  };
  ytStatus();
  $("#yt_up").onclick = () => $("#yt_file").click();
  $("#yt_file").onchange = async () => {
    const f = $("#yt_file").files[0]; if (!f) return;
    try { const r = await api("POST", "youtube/cookies", undefined, f); $("#yt_msg").textContent = `✓ Signed in: ${r.cookies} YouTube cookies saved. Use "Test playback" to check.`; ytStatus(); }
    catch (e) { $("#yt_msg").textContent = "⚠ " + e.message; }
    $("#yt_file").value = "";
  };
  $("#yt_rm").onclick = async () => { if (!confirm("Remove the YouTube sign-in?")) return; await api("DELETE", "youtube/cookies"); $("#yt_msg").textContent = "Signed out."; ytStatus(); };
  $("#yt_test").onclick = async () => {
    const url = prompt("A YouTube video to test with (leave empty for YouTube's first-ever video):", "");
    if (url === null) return;
    $("#yt_msg").innerHTML = '<span class="spin"></span> Asking YouTube…';
    try {
      const r = await api("GET", "youtube/test" + (url.trim() ? `?url=${encodeURIComponent(url.trim())}` : ""));
      $("#yt_msg").textContent = `✅ “${r.title}” can play: ${r.height ? r.height + "p" : "stream"} (format ${r.format}).`;
    } catch (e) { $("#yt_msg").textContent = "❌ " + e.message; }
  };
  $("#yt_update").onclick = async () => { await api("POST", "youtube/update"); $("#yt_msg").textContent = "Updating yt-dlp and Deno in the background…"; ytStatus(); };
  $("#save").onclick = async () => {
    const d = collect();
    const c1 = $("#lock_new_code").value.trim(), c2 = $("#lock_new_code2").value.trim();
    if (c1 || c2) {
      if (c1 !== c2) return toast("The two lock codes don't match", true);
      if (!/^[0-9]{4,8}$/.test(c1)) return toast("The lock code must be 4 to 8 digits", true);
      d.lock_new_code = c1;
    }
    try {
      await api("POST", "settings", d); toast("Settings saved");
      $("#lock_new_code").value = $("#lock_new_code2").value = "";
      folders = (await api("GET", "settings")).folders || [];      // (new folders get their ids when saved)
      drawFolders(); loadStatus(); pollFolders();
    } catch (e) { toast(e.message, true); }
  };
  // ---- folders
  let folders = JSON.parse(JSON.stringify(s.folders || [])), foStatus = {};
  const FO_KINDS = [["auto", "Work it out from the names"], ["shows", "TV shows"], ["movies", "Movies"], ["music", "Music videos"],
    ["other", "Short videos (ads, bumpers, clips)"]];
  const readFolders = () => $$(".fo", $("#fo_list")).map((row) => {
    const f = { id: row.dataset.id || "" };
    $$("[data-k]", row).forEach((el) => (f[el.dataset.k] = el.value.trim()));
    return f;
  });
  const foLine = (f) => {
    const x = foStatus[f.id];
    if (!f.id) return "Not saved yet.";
    if (!x || !x.state) return "Not read yet.";
    if (x.state === "queued" || x.state === "listing") return `<span class="spin"></span> Looking for videos…`;
    if (x.state === "reading") return `<span class="spin"></span> Reading ${x.done} of ${x.total} videos…`;
    if (x.state === "error") return `⚠ ${esc(x.error)}`;
    const bits = [x.shows ? `${x.shows} show${x.shows === 1 ? "" : "s"} (${x.episodes} episodes)` : "",
      x.movies ? `${x.movies} movie${x.movies === 1 ? "" : "s"}` : "", x.other ? `${x.other} other` : ""].filter(Boolean);
    return x.items ? `✓ ${x.items} video${x.items === 1 ? "" : "s"}: ${bits.join(", ")} · ${x.minutes < 90 ? `${x.minutes} minute${x.minutes === 1 ? "" : "s"}` : `${x.hours} hours`}` +
      (x.failed ? ` · ${x.failed} couldn't be read (see the log)` : "") + (x.finished ? ` · read ${esc(fmtWhen(x.finished))}` : "")
      : "⚠ No videos found there" + (x.failed ? ` (${x.failed} couldn't be read; see the log)` : "") + ".";
  };
  const drawFolders = () => {
    const list = $("#fo_list");
    if (!list) return;
    list.innerHTML = folders.length ? folders.map((f, i) => `<div class="fo" data-id="${esc(f.id || "")}" data-i="${i}">
      <div class="form">
        <label class="f">Name<input type="text" data-k="name" value="${esc(f.name || "")}" placeholder="TV shows"></label>
        <label class="f fo_path">Folder or web address<span class="row" style="gap:6px;flex-wrap:nowrap"><input type="text" data-k="path" value="${esc(f.path || "")}"
          placeholder="D:\\Videos\\TV or /mnt/media/tv or http://nas:8080/tv/" spellcheck="false"><button class="btn small" type="button" data-browse>Browse…</button></span></label>
        <label class="f">What's in it<select data-k="kind">${FO_KINDS.map(([v, l]) => `<option value="${v}" ${(f.kind || "auto") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="f fo_cred">Share user name <span class="sub">(optional)</span><input type="text" data-k="username" value="${esc(f.username || "")}" placeholder="NAS\\user" autocomplete="off"></label>
        <label class="f fo_cred">Share password<input type="password" data-k="password" value="${esc(f.password || "")}" autocomplete="new-password"></label>
      </div>
      <div class="row" style="margin-top:8px"><span class="sub fo_st">${foLine(f)}</span><span class="spacer"></span>
        ${f.id ? `<button class="btn small" type="button" data-rescan>Read again</button>` : ""}<button class="btn small danger" type="button" data-rm>Remove</button></div></div>`).join("")
      : `<p class="sub">No folders yet.</p>`;
    $$(".fo", list).forEach((row) => {
      const path = $("[data-k=path]", row);
      const creds = () => $$(".fo_cred", row).forEach((el) => (el.style.display = /^\\\\/.test(path.value.trim()) ? "" : "none"));
      path.oninput = creds; creds();
      $("[data-rm]", row).onclick = () => { folders = readFolders(); folders.splice(+row.dataset.i, 1); drawFolders(); };
      $("[data-browse]", row).onclick = () => browseFolder(path.value.trim(), (p) => { path.value = p; creds();
        const nm = $("[data-k=name]", row); if (!nm.value) nm.value = p.replace(/[\\/]+$/, "").split(/[\\/]/).pop(); });
      const re = $("[data-rescan]", row);
      if (re) re.onclick = async () => { foStatus = Object.fromEntries((await api("POST", "files/scan", { id: row.dataset.id, force: false })).folders.map((x) => [x.id, x])); drawFolders(); pollFolders(); };
    });
  };
  $("#fo_add").onclick = () => { folders = readFolders(); folders.push({ kind: "auto" }); drawFolders(); $$("#fo_list .fo [data-k=path]").pop().focus(); };
  let foTimer = 0;
  const pollFolders = async () => {
    clearTimeout(foTimer);
    if (!$("#fo_list")) return;
    try { foStatus = Object.fromEntries((await api("GET", "files/status")).folders.map((x) => [x.id, x])); } catch (e) { return; }
    $$(".fo", $("#fo_list")).forEach((row) => { const f = { id: row.dataset.id }; const el = $(".fo_st", row); if (el) el.innerHTML = foLine(f); });
    if (Object.values(foStatus).some((x) => ["queued", "listing", "reading"].includes(x.state))) foTimer = setTimeout(pollFolders, 1500);
  };
  drawFolders(); pollFolders();
  if ((st?.servers || []).some((x) => x.kind === "jellyfin")) test();
}

// the folder picker: folders on the computer Bumperline runs on (not the one this page is open on)
function browseFolder(start, done, what = "videos") {
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  wrap.innerHTML = `<div class="card modal" style="width:min(620px,94vw)"><h2>Choose a folder</h2>
    <p class="sub" style="margin-top:-6px">Folders on the computer ${esc(BRAND.short || BRAND.name)} runs on. A network share can be typed in instead (<code>\\\\server\\share</code>).</p>
    <div class="row" style="gap:6px;flex-wrap:nowrap"><button class="btn small" type="button" id="bf_up" title="Up one folder">↑</button>
      <input type="text" id="bf_path" style="flex:1" spellcheck="false"><button class="btn small" type="button" id="bf_go">Go</button></div>
    <div id="bf_list" class="bflist"></div><p class="sub" id="bf_note"></p>
    <div class="row"><span class="spacer"></span><button class="btn" type="button" id="bf_cancel">Cancel</button><button class="btn primary" type="button" id="bf_use">Use this folder</button></div></div>`;
  document.body.appendChild(wrap);
  let cur = null;
  const open = async (p) => {
    $("#bf_list", wrap).innerHTML = `<p class="sub"><span class="spin"></span> Opening…</p>`;
    try {
      cur = await api("GET", "files/browse?path=" + encodeURIComponent(p || ""));
      $("#bf_path", wrap).value = cur.path;
      $("#bf_up", wrap).disabled = cur.parent === null;
      $("#bf_use", wrap).disabled = !cur.path;
      $("#bf_list", wrap).innerHTML = cur.dirs.length ? cur.dirs.map((d, i) => `<button type="button" data-d="${i}">📁 ${esc(d.name)}</button>`).join("")
        : `<p class="sub">No folders inside.</p>`;
      $("#bf_note", wrap).textContent = !cur.path ? "Choose a drive." : what === "pictures"
        ? (cur.pictures ? `${cur.pictures} picture${cur.pictures === 1 ? "" : "s"} right in this folder (folders inside it are read too).` : "Folders inside this one are read too.")
        : (cur.videos ? `${cur.videos} video file${cur.videos === 1 ? "" : "s"} right in this folder (folders inside it are read too).` : "Folders inside this one are read too.");
      $$("[data-d]", wrap).forEach((b) => (b.onclick = () => open(cur.dirs[+b.dataset.d].path)));
    } catch (e) { $("#bf_list", wrap).innerHTML = `<p class="sub">⚠ ${esc(e.message)}</p>`; }
  };
  $("#bf_up", wrap).onclick = () => cur && cur.parent !== null && open(cur.parent);
  $("#bf_go", wrap).onclick = () => open($("#bf_path", wrap).value.trim());
  $("#bf_path", wrap).onkeydown = (e) => { if (e.key === "Enter") open($("#bf_path", wrap).value.trim()); };
  $("#bf_cancel", wrap).onclick = () => wrap.remove();
  $("#bf_use", wrap).onclick = () => { if (cur && cur.path) { done(cur.path); wrap.remove(); } };
  open(start && !/^https?:/i.test(start) ? start : "");
}

// --------------------------------------------------------------------------- updates
// release notes are plain text / light markdown: show them as text, with headings and bullets kept readable
const notesHtml = (md) => esc(md || "").replace(/^#{1,6}\s*(.+)$/gm, "<b>$1</b>").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
  .replace(/^\s*[-*]\s+/gm, "• ").replace(/\n/g, "<br>");
async function drawUpdates(u) {
  if (!$("#up_state")) return;
  try { u = u || await api("GET", "update"); } catch (e) { $("#up_state").textContent = e.message; return; }
  const lt = u.latest;
  let h = `<div class="kv"><span>This server</span><b>Version ${esc(u.version)}</b>
    <span>Newest version</span><b>${lt ? `Version ${esc(lt.version)}${lt.published ? ` <span class="sub">(${esc(new Date(lt.published).toLocaleDateString(LOC))})</span>` : ""}` : "—"}</b>
    <span>Last checked</span><span>${u.checked ? fmtWhen(u.checked) : "never"}</span></div>`;
  if (u.error) h += `<p style="color:var(--red)">⚠ ${esc(u.error)}</p>`;
  if (u.busy) h += `<p><span class="spin"></span> ${esc(u.progress || (u.busy[0].toUpperCase() + u.busy.slice(1) + "…"))}</p>`;
  else if (u.available) h += `<div class="card" style="margin-top:12px;background:var(--panel2);box-shadow:none">
      <h3 style="margin-top:0">What's new in ${esc(lt.version)}</h3><div class="sub" style="max-height:260px;overflow:auto">${notesHtml(lt.notes) || "No notes."}</div>
      ${lt.page ? `<p class="sub"><a href="${esc(lt.page)}" target="_blank" rel="noopener">${lt.sha ? "See the changes on GitHub" : "Read it on GitHub"}</a></p>` : ""}</div>`;
  else if (lt) h += `<p>✅ You're on the newest version.</p>`;
  h += `<div class="row" style="margin-top:12px;gap:8px">
    ${u.available && !u.busy && !u.docker ? `<button class="btn primary" id="up_install">${ic("download")} Install ${esc(lt.version)} now</button>` : ""}
    <button class="btn" id="up_check" ${u.busy ? "disabled" : ""}>${ic("refresh")} Check now</button>
    ${u.rollback && !u.busy ? `<button class="btn" id="up_rollback" title="Put back the version that was running before the last update">${ic("arrowleft")} Roll back to ${esc(u.rollback.version)}</button>` : ""}</div>`;
  if (u.git) h += `<p class="sub">This copy is a git checkout: installing runs <code>git pull</code>.</p>`;
  if (u.docker) h += `<p class="sub">${ic("info")} ${esc(u.docker_hint)}</p>`;
  $("#up_state").innerHTML = h;
  // in Docker an update is a new image: the server can't install one by itself
  const autoOpt = $("#update_mode") && $("#update_mode").querySelector('option[value="auto"]');
  if (autoOpt && u.docker) { autoOpt.disabled = true; autoOpt.textContent = "Install it by itself (not in Docker)"; }
  const t = u.tvapp || {};
  let tv = `<div class="kv"><span>Built app on this server</span><b>${t.apk ? `Version ${esc(t.apk.name)} <span class="sub">(build ${t.apk.code})</span>` : "Not built yet"}</b>
    <span>App in this version's source</span><b>${t.source ? `Version ${esc(t.source.name)} <span class="sub">(build ${t.source.code})</span>` : "—"}</b></div>`;
  if (t.jdk) tv += `<p class="sub">Java: <code>${esc(t.jdk)}</code></p>`;
  if (t.getting_tools) tv += `<p><span class="spin"></span> Downloading the build tools (about 90 MB, plus about 200 MB of Java if this computer has none; each checked against its published checksum)…</p>`;
  if (t.building) tv += `<p><span class="spin"></span> Building the TV app… (a minute or two)</p>`;
  else if (t.build_error) tv += `<p style="color:var(--red)">⚠ ${esc(t.build_error)}</p>`;
  if (!t.apk && !t.building) tv += `<p>No TV app has been built on this server yet. The <a href="/app" target="_blank">TV app page</a> explains how;
    once it's built, this server keeps it up to date${t.can_build ? "" : " when this computer has the build tools"}.</p>`;
  if (t.outdated && !t.building) tv += t.can_build
    ? `<p>The source has a newer app than the one built here.</p>`
    : `<p>The source has a newer app than the one built here, but this computer can't build it yet.</p>`;
  if (!t.can_build && !t.getting_tools) tv += `<p class="sub">To build the app here, this computer needs:</p><ul class="sub">${t.missing.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>`;
  tv += `<div class="row" style="gap:8px;margin:8px 0">${t.can_build && !t.building ? `<button class="btn" id="up_build">${ic("refresh")} Rebuild the TV app now</button>` : ""}
    ${t.can_make_key ? `<button class="btn" id="up_key">${ic("lock")} Create a new signing key</button>` : ""}
    ${t.tools_missing && !t.getting_tools ? `<button class="btn" id="up_tools">${ic("download")} Download the build tools</button>` : ""}
    <a class="btn" href="/app" target="_blank">${ic("tv")} TV app page</a></div>
    <p class="sub">TVs running app 1.5 or newer offer the update by themselves (Android asks to confirm). Older apps are told to install it once from
    <code>${esc(location.host)}/app.apk</code>.</p>`;
  $("#up_tv").innerHTML = tv;
  const again = () => setTimeout(() => drawUpdates(), 1500);
  if (u.busy || t.building || t.getting_tools) again();
  if ($("#up_tools")) $("#up_tools").onclick = async () => { try { await api("POST", "update/tvapp-tools"); drawUpdates(); } catch (e) { toast(e.message, true); } };
  if ($("#up_check")) $("#up_check").onclick = async () => { $("#up_check").disabled = true; try { drawUpdates(await api("POST", "update/check")); loadStatus(); } catch (e) { toast(e.message, true); } };
  if ($("#up_install")) $("#up_install").onclick = () => installUpdate(lt.version);
  if ($("#up_rollback")) $("#up_rollback").onclick = async () => {
    if (!confirm(`Go back to version ${u.rollback.version}? The server restarts (about 10 seconds).`)) return;
    const before = (await api("GET", "status")).started;
    try { await api("POST", "update/rollback"); } catch (e) { return toast(e.message, true); }
    waitForRestart(before, `Going back to version ${u.rollback.version}…`);
  };
  if ($("#up_key")) $("#up_key").onclick = async () => {
    if (!confirm("Create a new signing key for the TV app?\n\nOnly do this if no TV has the app from this server yet. TVs that already " +
      "have it can't install updates signed with a new key: for those, copy keystore.properties and its .keystore file from the " +
      "old server into " + t.keys + " instead.")) return;
    try { await api("POST", "update/tvapp-key"); toast("Signing key created: building the TV app"); drawUpdates(); } catch (e) { toast(e.message, true); } };
  if ($("#up_build")) $("#up_build").onclick = async () => { try { await api("POST", "update/tvapp-build"); drawUpdates(); } catch (e) { toast(e.message, true); } };
}
async function installUpdate(ver) {
  if (!confirm(`Install version ${ver} now? Your settings are backed up first, then the server restarts (about 10 seconds), and anyone watching sees a short interruption.`)) return;
  const before = (await api("GET", "status")).started;
  try { await api("POST", "update/install"); } catch (e) { return toast(e.message, true); }
  const ov = document.createElement("div");
  ov.style.cssText = "position:fixed;inset:0;background:#000c;display:grid;place-items:center;z-index:80;color:#fff;font-size:20px;text-align:center;padding:20px";
  ov.innerHTML = `<div><div style="font-size:48px">⬇</div><div id="up_msg">Updating to version ${esc(ver)}…</div></div>`;
  document.body.appendChild(ov);
  const t0 = Date.now();
  while (Date.now() - t0 < 15 * 60000) {
    await new Promise((r) => setTimeout(r, 1200));
    let u;
    try { u = await api("GET", "update"); } catch { break; }           // the server is restarting
    if (u.started && u.started !== before) break;
    if (u.busy) { $("#up_msg").textContent = u.progress || "Updating…"; continue; }
    if (u.error) { ov.remove(); toast(u.error, true); return drawUpdates(u); }
    if ((u.last_install || {}).to === ver) break;
  }
  ov.remove();
  waitForRestart(before, `Restarting with version ${ver}…`);
}

async function restartServer() {
  if (!confirm("Restart the server now? Everyone watching sees a few seconds of interruption.")) return;
  let before = null;
  try { before = (await api("GET", "status")).started; } catch { }
  try { await api("POST", "server/restart"); } catch (e) { return toast(e.message, true); }
  waitForRestart(before, "Restarting the server…");
}
async function waitForRestart(before, message) {
  const ov = document.createElement("div");
  ov.style.cssText = "position:fixed;inset:0;background:#000c;display:grid;place-items:center;z-index:80;color:#fff;font-size:20px;text-align:center";
  ov.innerHTML = `<div><div style="font-size:48px">↻</div><div id="rs_msg">${esc(message)}</div><div class="sub" id="rs_sub" style="margin-top:8px"></div></div>`;
  document.body.appendChild(ov);
  const t0 = Date.now();
  await new Promise((r) => setTimeout(r, 1500));
  while (Date.now() - t0 < 90000) {
    try {
      const st = await (await fetch("/api/status", { headers: { "X-Unlock": unlockTok() }, cache: "no-store" })).json();
      if (st.started && st.started !== before) {
        $("#rs_msg").textContent = "Back on the air ✓";
        await new Promise((r) => setTimeout(r, 800));
        location.reload(); return;
      }
    } catch { }
    $("#rs_sub").textContent = `${Math.round((Date.now() - t0) / 1000)} s`;
    await new Promise((r) => setTimeout(r, 1000));
  }
  $("#rs_msg").textContent = "The server hasn’t come back yet — check its window or broadcast.log.";
}

// --------------------------------------------------------------------------- video encoders (GPU)
function wireEncoders(enc) {
  const showDev = () => {
    $("#vaapi_wrap").style.display = $("#video_encoder").value === "h264_vaapi" ? "" : "none";
    $("#hwdec_wrap").style.display = ["", "libx264"].includes($("#video_encoder").value) ? "none" : "";
    $("#preset_note").textContent = {
      h264_amf: "AMD: up to veryfast = speed, faster and fast = balanced, medium = quality",
      h264_nvenc: "NVIDIA: ultrafast and superfast are the same (p1); medium = p5",
      h264_vaapi: "Not used by VAAPI", h264_videotoolbox: "Not used on a Mac" }[$("#video_encoder").value] || "";
  };
  $("#video_encoder").addEventListener("change", showDev); showDev();
  api("GET", "settings/encoders").then((d) => {        // the graphics devices this computer has
    const sel = $("#vaapi_device"), cur = sel.value;
    const opts = (d.nodes || []).filter((n) => n.vendor !== "NVIDIA");
    sel.innerHTML = `<option value="">Automatic (AMD first)</option>` + opts.map((n) => `<option value="${esc(n.path)}">${esc(n.label)}</option>`).join("") +
      (cur && !opts.some((n) => n.path === cur) ? `<option value="${esc(cur)}">${esc(cur)} (not found)</option>` : "");
    sel.value = cur;
  }).catch(() => { });
  // ---- tune for this computer
  const TUNE_RES = { "854x480": "480p", "1280x720": "720p", "1920x1080": "1080p" };
  const drawTune = (t) => {
    const box = $("#tune_res");
    if (!box || !t || (!t.running && !t.results && !t.error)) return;
    const hw = t.hardware, rec = t.recommended;
    const pct = t.total ? Math.round(100 * (t.done || 0) / t.total) : 0;
    const gpuLine = (hw?.gpus || []).map((g) => `${esc(g.name)}${g.memory_gb ? ` (${g.memory_gb} GB)` : ""}${g.driver ? `, driver ${esc(g.driver)}` : ""}`).join(" · ");
    const rows = (t.results || []).map((r) => `<tr class="${rec && r.encoder === rec.encoder && r.res === rec.resolution && (r.preset || "") === (rec.preset_tested || "") && !!r.hwdec === !!rec.hw_decode ? "pick" : ""}">
        <td>${esc(r.label)}</td><td>${TUNE_RES[r.res] || esc(r.res)}</td><td>${esc(r.preset || "—")}${r.encoder === "h264_amf" && r.preset ? ` <span class="sub">(${{ veryfast: "speed", fast: "balanced", medium: "quality" }[r.preset] || ""})</span>` : ""}</td>
        <td class="num">${r.speed ? r.speed.toFixed(1) + "×" : r.skipped ? "skipped" : "—"}</td>
        <td class="num">${r.cpu ? r.cpu.toFixed(2) : "—"}</td>
        <td class="num">${r.speed ? (r.channels >= 1 ? `about ${r.channels}` : "too slow") : "—"}${r.together ? `<div class="sub">${t.channels} at once: ${r.together.toFixed(2)}×</div>` : ""}</td>
        <td class="sub">${esc(r.problem && !r.skipped ? r.problem : "")}</td></tr>`).join("");
    box.innerHTML = `${hw ? `<div class="sub" style="margin:10px 0 6px"><b>This computer:</b> ${esc(hw.cpu || "processor")}${hw.cores ? `, ${hw.cores} cores` : ""}${hw.threads ? ` / ${hw.threads} threads` : ""}${hw.ram_gb ? ` · ${hw.ram_gb} GB memory` : ""}${gpuLine ? ` · ${gpuLine}` : ""}${hw.docker ? " · in Docker" : ""}</div>` : ""}
      ${t.watching ? `<div class="sub warn">⚠ ${t.watching} channel${t.watching > 1 ? "s were" : " was"} running during the test, so the numbers are a bit low.</div>` : ""}
      ${t.running ? `<div class="tuneprog"><div style="width:${pct}%"></div></div><div class="sub"><span class="spin"></span> ${esc(t.step || "")}</div>` : ""}
      ${t.error ? `<div class="warnbox">Tuning stopped: ${esc(t.error)}</div>` : ""}
      ${rec ? `<div class="tunerec"><div><b>${rec.enough ? "Suggested" : "Closest it gets"}:</b> ${esc(rec.label.replace(" + decoding", ""))}${rec.hw_decode ? ", decoding on the card too" : ""} · ${TUNE_RES[rec.resolution] || esc(rec.resolution)} at ${rec.framerate} fps ·
          preset <b>${esc(rec.preset)}</b> · <b>${rec.bitrate} kbps</b><div class="sub">${rec.enough
            ? `Should handle about ${rec.channels} channel${rec.channels === 1 ? "" : "s"} at once${rec.checked && t.channels > 1 ? ` (checked with ${t.channels} running together: ${rec.checked.toFixed(2)}× real time each)` : ""}.`
            : `Nothing here kept up with ${t.channels} channels at once with room to spare; this one manages about ${rec.channels}. Fewer channels at once, a lower resolution, or a graphics card would help.`}
          ${rec.encoder === "h264_nvenc" ? " GeForce cards encode at most 8 streams at once for the whole computer, including Jellyfin's own transcoding." : ""}</div></div>
          <button class="btn primary small" id="tune_use" type="button">Use these settings</button></div>` : ""}
      ${rows ? `<details ${t.running ? "open" : ""} style="margin-top:8px"><summary class="sub">All test results</summary><div style="overflow-x:auto"><table class="tunetab">
        <tr><th>Encoder</th><th>Size</th><th>Preset</th><th class="num">Speed</th><th class="num" title="Processor cores one channel keeps busy">Cores used</th><th class="num">Channels</th><th></th></tr>${rows}</table></div>
        <p class="sub">Speed is how much faster than real time one channel runs on its own (1× just keeps up). Cores used is how much of the
          processor one channel keeps busy. The channel estimate needs both: each channel fast enough by itself, and all of them together
          within ${hw?.threads ? `this computer's ${hw.threads} threads` : "the processor"}, with room left for heavier shows (4K, HEVC, HDR) and for Jellyfin itself.
          On NVIDIA, ultrafast and superfast are the same setting.</p></details>` : ""}`;
    if ($("#tune_use")) $("#tune_use").onclick = () => {
      $("#video_encoder").value = rec.encoder; showDev();
      if (rec.device && $("#vaapi_device")) $("#vaapi_device").value = rec.device;
      $("#resolution").value = rec.resolution; $("#framerate").value = String(rec.framerate);
      $("#encoder_preset").value = rec.preset; $("#video_bitrate_kbps").value = rec.bitrate;
      $("#hw_decode").checked = !!rec.hw_decode;
      toast("Filled in: click Save settings to switch (channels being watched restart)");
    };
  };
  let tuneTimer = null;
  const pollTune = async () => {
    clearTimeout(tuneTimer);
    try {
      const t = await api("GET", "settings/tune");
      if (!$("#tune_res")) return;
      if (t.channels && document.activeElement !== $("#tune_n")) $("#tune_n").value = t.channels;
      drawTune(t);
      $("#tune_go").disabled = !!t.running;
      if (t.running) tuneTimer = setTimeout(pollTune, 1000);
    } catch { /* page left */ }
  };
  $("#tune_go").onclick = async () => {
    $("#tune_go").disabled = true;
    try { await api("POST", "settings/tune", { channels: Math.max(1, Math.min(12, +$("#tune_n").value || 2)), fps: +$("#framerate").value }); }
    catch (e) { toast(e.message, true); }
    pollTune();
  };
  pollTune();
  $("#enc_find").onclick = async () => {
    const b = $("#enc_find"); b.disabled = true; b.textContent = "Testing…";
    $("#enc_res").innerHTML = '<p class="sub">Testing the encoders…</p>';
    try {
      const d = await api("POST", "settings/encoders");
      $("#enc_res").innerHTML = `<div class="stack" style="gap:6px">${d.results.map((r, i) => `<div class="row bkrow">
          <div style="flex:1;min-width:220px"><b>${r.ok ? "✅" : "❌"} ${esc(r.label)}</b>
            ${r.ok ? "" : `<div class="sub">${esc(r.problem || "doesn't work here")}</div>`}</div>
          ${r.ok ? `<button class="btn small" data-encuse="${i}" type="button">Use this</button>` : ""}</div>`).join("")}</div>
        <p class="sub">The CPU always works but takes the most power; a graphics encoder lets one computer run more channels at once.</p>`;
      $$("[data-encuse]").forEach((btn) => (btn.onclick = () => {
        const r = d.results[+btn.dataset.encuse];
        $("#video_encoder").value = r.encoder; showDev();
        if (r.device) $("#vaapi_device").value = r.device;
        toast(`${r.label} selected: click Save settings to switch`);
      }));
    } catch (e) { $("#enc_res").textContent = e.message; }
    b.disabled = false; b.textContent = "🔍 Find encoders that work here";
  };
}

// --------------------------------------------------------------------------- programming blocks: YAML import
function blockExample(ch) {
  const srcs = (ch.sources || []).filter((x) => x.type !== "youtube").slice(0, 2);
  const spec = (x) => `{${x.type}: ${JSON.stringify(x.name || x.id)}, id: ${JSON.stringify(x.id)}${x.server ? `, server: ${x.server}` : ""}}`;
  const a = srcs[0] ? spec(srcs[0]) : '{series: "The Simpsons"}', b = srcs[1] ? spec(srcs[1]) : '{series: "Futurama"}';
  return `# A schedule for this channel. Names are looked up on your media server when you click Check.
version: 1
collections:
  show_a: ${a}
  show_b: ${b}
  # promos: {collection: "Station Promos"}

blocks:
  - name: Prime Time
    segments:
      - {collection: show_a, count: 1}              # in order, one episode each time round
      # - {collection: promos, role: interstitial}  # a promo between them
      - {collection: show_b, count: 1}              # add  on_end: restart  to start both over together

# standard keeps the channel's usual scheduling around the clock; a block's name makes it the regular programming
regular: standard

lineup:
  - {days: weekdays, at: "20:00", end: "22:00", block: Prime Time}

# Recreate a day exactly: each airing ends where the next one starts.
# days:
#   - date: 1994-09-17
#     lineup:
#       - {at: "07:00", block: Prime Time}
#       - {at: "09:00", play: [{collection: show_a, items: [S02E05]}]}
#       - {at: "09:30", end: "10:00", collection: show_b}
`;
}
function blockImportDialog(ch, isDirty) {
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  wrap.innerHTML = `<div class="card modal" style="width:min(820px,96vw)"><h2>Import a schedule file</h2>
    <p class="sub" style="margin-top:0">YAML (or JSON) with collections, programming blocks, the regular programming and a lineup of airings.
      The format is in the guide under “Programming blocks”. Nothing changes until you click <b>Import</b>; importing replaces this channel's
      blocks and the airings from the last imported file (time slots and marathons made on this page stay).</p>
    <div class="row" style="flex-wrap:wrap;gap:8px"><label class="btn small">📄 Open a file…<input type="file" id="bi_file" accept=".yaml,.yml,.json,.txt" hidden></label>
      <button class="btn small" id="bi_current">Start from this channel's blocks</button><button class="btn small" id="bi_example">Insert an example</button></div>
    <textarea id="bi_text" spellcheck="false" aria-label="Schedule file" style="width:100%;min-height:300px;margin-top:10px;font-family:ui-monospace,Consolas,monospace;font-size:13px;tab-size:2"></textarea>
    <div id="bi_report" aria-live="polite" style="margin-top:10px"></div>
    <div class="row" style="margin-top:12px"><span class="spacer"></span><button class="btn" id="bi_cancel">Cancel</button>
      <button class="btn" id="bi_check">Check</button><button class="btn primary" id="bi_go" disabled>Import</button></div></div>`;
  document.body.appendChild(wrap);
  const text = $("#bi_text", wrap), rep = $("#bi_report", wrap), go = $("#bi_go", wrap);
  let checked = null;
  text.oninput = () => { if (checked !== text.value) go.disabled = true; };
  text.addEventListener("keydown", (e) => {             // Tab indents (two spaces) instead of leaving the box
    if (e.key !== "Tab" || e.shiftKey) return;
    e.preventDefault(); const p = text.selectionStart; text.setRangeText("  ", p, text.selectionEnd, "end"); text.oninput();
  });
  $("#bi_cancel", wrap).onclick = () => wrap.remove();
  $("#bi_example", wrap).onclick = () => { text.value = blockExample(ch); text.oninput(); text.focus(); };
  $("#bi_current", wrap).onclick = async () => {
    try {
      const r = await fetch(`/api/channels/${ch.id}/blocks/export`, { headers: { "X-Unlock": unlockTok() } });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
      text.value = await r.text(); text.oninput();
    } catch (e) { toast(e.message, true); }
  };
  $("#bi_file", wrap).onchange = async (e) => { const f = e.target.files[0]; if (f) { text.value = await f.text(); text.oninput(); } };
  const show = (r) => {
    const list = (arr, cls, icon) => arr.map((x) => `<div class="${cls}"><span>${icon}</span><span><code>${esc(x.where)}</code> ${esc(x.msg)}</span></div>`).join("");
    const s = r.summary || {};
    rep.innerHTML = (r.ok ? `<div class="bi_ok">✓ <b>Looks good.</b> ${s.blocks ?? 0} block${s.blocks === 1 ? "" : "s"}, ${s.segments ?? 0} segment${s.segments === 1 ? "" : "s"},
        ${s.airings ?? 0} airing${s.airings === 1 ? "" : "s"}. Regular programming: <b>${esc(s.regular || "standard (unchanged)")}</b>.
        ${(s.lines || []).length ? `<ul>${s.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}</div>`
      : `<div class="bi_bad"><b>${r.errors.length} problem${r.errors.length === 1 ? "" : "s"} to fix</b> before this can be imported:</div>`) +
      list(r.errors || [], "bi_err", "✕") + list(r.warnings || [], "bi_warn", "⚠");
  };
  const send = async (apply) => {
    const btn = apply ? go : $("#bi_check", wrap);
    btn.disabled = true; const label = btn.textContent; btn.innerHTML = `<span class="spin"></span> ${apply ? "Importing" : "Checking"}…`;
    try {
      const v = text.value, r = await api("POST", `channels/${ch.id}/blocks/import`, { text: v, apply });
      show(r);
      checked = r.ok ? v : null;
      if (apply && r.applied) {
        wrap.remove(); toast("Imported. The schedule is being updated in the background."); route();
        return;
      }
    } catch (e) { rep.innerHTML = `<div class="bi_err"><span>✕</span><span>${esc(e.message)}</span></div>`; }
    finally { btn.textContent = label; $("#bi_check", wrap).disabled = false; go.disabled = !checked; }
  };
  $("#bi_check", wrap).onclick = () => send(false);
  go.onclick = () => {
    if (isDirty() && !confirm("This page has unsaved changes. Importing reloads the channel, so they'd be lost. Import anyway?")) return;
    send(true);
  };
}

// --------------------------------------------------------------------------- sharing channels (export / import)
function exportDialog(ch) {
  const ms = (ch.sources || []).concat(ch.exclude || [], ch.filler_sources || [], ...(ch.slots || []).map((s) => s.sources || []))
    .filter((x) => x.type !== "youtube");
  const jf = ms.length;
  const names = [...new Set(ms.map((x) => SERVER_LABEL[x.server || "jellyfin"]))].join(" and ");
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  wrap.innerHTML = `<div class="card modal" style="width:min(560px,94vw)"><h2>Export ${esc(ch.number)} ${esc(ch.name)}</h2>
    <p>Saves this channel to a small file you can send to someone. They add it with <b>⬆ Import channel</b> on their Channels page.</p>
    <ul class="sub" style="padding-left:18px;line-height:1.6">
      <li><b>Included:</b> everything on the Appearance and Scheduling tabs: name, number, logo, theme, clock, banners, music-channel and
        subtitle settings, sources, order, start times, balancing, time slots, marathons and programming blocks.</li>
      <li><b>Not included:</b> commercial breaks, bumpers, and music folders on this computer.</li>
      ${jf ? `<li style="color:var(--accent)"><b>${jf} source${jf === 1 ? " comes" : "s come"} from ${esc(names)}.</b> Those point at items on <i>your</i> server,
        so they only work for someone connected to the same ${esc(names)} server. YouTube sources work for anyone.</li>` : `<li>Every source is from YouTube, so it works on anyone's server.</li>`}
    </ul>
    <div class="row"><span class="spacer"></span><button class="btn" id="ex_cancel">Cancel</button><button class="btn primary" id="ex_go">⬇ Download</button></div></div>`;
  document.body.appendChild(wrap);
  $("#ex_cancel", wrap).onclick = () => wrap.remove();
  $("#ex_go", wrap).onclick = async () => {
    try { await downloadBlob(`/api/channels/${ch.id}/export`, "channel.bumperline-channel.json"); wrap.remove(); }
    catch (e) { toast(e.message, true); }
  };
}
async function importDialog(file) {
  let info;
  try { info = await api("POST", "channel-import/inspect", undefined, file); }
  catch (e) { return toast(e.message, true); }
  const foreign = info.jellyfin && !info.same_jellyfin;
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  const bits = [info.youtube ? `${info.youtube} YouTube source${info.youtube === 1 ? "" : "s"}` : "",
    info.jellyfin ? `${info.jellyfin} ${(info.servers || ["Jellyfin"]).join(" / ")} source${info.jellyfin === 1 ? "" : "s"}` : "",
    info.slots ? `${info.slots} time slot${info.slots === 1 ? "" : "s"}` : "", info.marathons ? `${info.marathons} marathon${info.marathons === 1 ? "" : "s"}` : "",
    info.theme ? `theme: ${info.theme}` : "", info.logo ? "with its logo" : "", info.music ? "🎵 music channel" : "", info.kids ? "🧸 kids channel" : ""].filter(Boolean);
  wrap.innerHTML = `<div class="card modal" style="width:min(600px,94vw)"><h2>Import “${esc(info.name)}”</h2>
    <p class="sub">${esc(bits.join(" · "))}${info.exported ? `<br>Exported ${esc(fmtWhen(info.exported))}${info.app_version ? ` with version ${esc(info.app_version)}` : ""}` : ""}</p>
    ${!info.jellyfin ? `<p>✅ Every source is from YouTube, so this channel works on this server as it is.</p>` : info.same_jellyfin
      ? `<p>✅ This channel uses ${esc((info.servers || ["Jellyfin"]).join(" and "))}, and it comes from the same server${(info.servers || []).length > 1 ? "s" : ""} as this one${info.our_jellyfin ? ` (${esc(info.our_jellyfin)})` : ""}, so everything works.</p>`
      : `<div class="warnbox"><b>⚠ This channel uses ${esc((info.servers || ["Jellyfin"]).join(" and "))}</b> (in its ${esc(info.jellyfin_in.join(", "))}).
        Those sources point at items on the server it was exported from${info.their_jellyfin ? ` (${esc(info.their_jellyfin)})` : ""},
        so they won't find anything unless this server is connected to that same one. ${info.youtube ? "The YouTube sources work anywhere." : "It has no YouTube sources, so it would be empty here."}</div>
      <div class="stack" style="gap:6px;margin-top:10px">
        <label class="check"><input type="radio" name="imp_what" value="yt" ${info.youtube ? "checked" : "disabled"}> Import only the YouTube parts${info.youtube ? " (recommended)" : ""}</label>
        <label class="check"><input type="radio" name="imp_what" value="all" ${info.youtube ? "" : "checked"}> Import everything (fix those sources afterwards in the channel editor)</label></div>`}
    <div class="form" style="margin-top:12px"><label class="f">Channel number<input type="number" id="imp_num" min="1" step="1" value="${esc(info.number_free)}"></label></div>
    ${info.number_taken ? `<p class="sub">Channel ${esc(info.number)} is already taken here, so it gets ${esc(info.number_free)} unless you choose another.</p>` : ""}
    <p class="sub">Commercials and bumpers aren't part of a shared channel; set them up on the Commercials and Bumpers tabs if you like.</p>
    <div class="row"><span class="spacer"></span><button class="btn" id="imp_cancel">Cancel</button><button class="btn primary" id="imp_go">Import</button></div></div>`;
  document.body.appendChild(wrap);
  $("#imp_cancel", wrap).onclick = () => wrap.remove();
  $("#imp_go", wrap).onclick = async () => {
    const what = $("input[name=imp_what]:checked", wrap);
    const q = new URLSearchParams({ number: $("#imp_num", wrap).value || "" });
    if (foreign && what && what.value === "yt") q.set("youtube_only", "1");
    try {
      const ch = await api("POST", "channel-import?" + q, undefined, file);
      wrap.remove(); toast(`Added ${ch.number} ${ch.name}`);
      location.hash = "#/channel/" + ch.id;
    } catch (e) { toast(e.message, true); }
  };
}

// --------------------------------------------------------------------------- backup & restore
const fmtSize = (n) => n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`;
const fmtWhen = (t) => new Date(t * 1000).toLocaleString(LOC, { dateStyle: "medium", timeStyle: "short" });
const BK_KIND = { auto: "Automatic", manual: "Saved by you", uploaded: "Uploaded", "before-restore": "Before a restore" };
function bkSummary(m) {
  const c = m.counts || {};
  return [c.channels != null ? `${c.channels} channel${c.channels === 1 ? "" : "s"}` : "", c.bumpers ? `${c.bumpers} bumpers` : "",
    c.profiles ? `${c.profiles} profiles` : "", m.version ? `version ${m.version}` : "", m.host ? `from ${m.host}` : ""].filter(Boolean).join(" · ");
}
async function downloadBlob(url, fallbackName) {
  let r = await fetch(url, { headers: { "X-Unlock": unlockTok() } });
  if (r.status === 403) {
    const d = await r.clone().json().catch(() => ({}));
    if (d.locked && await askLockCode(d.error)) r = await fetch(url, { headers: { "X-Unlock": unlockTok() } });
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  const name = (/filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "") || [])[1] || fallbackName;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob()); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
function wireBackups() {
  const drawList = (d) => {
    const list = d.backups || [];
    $("#bk_list").innerHTML = (list.length ? `<div class="stack" style="gap:6px">${list.map((b) => `<div class="row bkrow">
        <div style="flex:1;min-width:220px"><b>${esc(fmtWhen(b.created))}</b> <span class="badge">${esc(BK_KIND[b.kind] || b.kind || "?")}</span>
          ${b.secrets === false ? '<span class="badge">no passwords</span>' : ""}${b.damaged ? '<span class="badge" style="color:var(--red)">damaged</span>' : ""}
          <div class="sub">${esc(bkSummary(b))} · ${fmtSize(b.size)}${b.note ? ` · ${esc(b.note)}` : ""}</div></div>
        <button class="btn small" data-bkget="${esc(b.name)}">Download</button>
        ${b.damaged ? "" : `<button class="btn small" data-bkrestore="${esc(b.name)}">Restore</button>`}
        <button class="btn small danger" data-bkdel="${esc(b.name)}" title="Delete">✕</button></div>`).join("")}</div>`
      : "No backups yet.") +
      `<p class="sub" style="margin-top:8px">Kept in <code>${esc(d.folder)}</code>.${d.last_error ? ` <span style="color:var(--red)">The last automatic backup failed: ${esc(d.last_error)}</span>` : ""}</p>`;
    $$("[data-bkget]").forEach((b) => (b.onclick = () => downloadBlob("/api/backups/" + encodeURIComponent(b.dataset.bkget), b.dataset.bkget).catch((e) => toast(e.message, true))));
    $$("[data-bkdel]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Delete this backup?")) return;
      try { drawList(await api("DELETE", "backups/" + encodeURIComponent(b.dataset.bkdel))); } catch (e) { toast(e.message, true); }
    }));
    $$("[data-bkrestore]").forEach((b) => (b.onclick = () => restoreDialog(list.find((x) => x.name === b.dataset.bkrestore))));
  };
  const load = () => api("GET", "backups").then(drawList).catch((e) => ($("#bk_list").textContent = e.message));
  load();
  $("#bk_secrets").onchange = () => ($("#bk_secrets_note").textContent = $("#bk_secrets").checked
    ? "The media server keys, admin password, map key and YouTube sign-in are in the file: keep it somewhere safe."
    : "Passwords and keys are left out. Restoring it keeps the ones the server already has.");
  $("#bk_download").onclick = async () => {
    const b = $("#bk_download"); b.disabled = true; b.textContent = "Preparing…";
    try { await downloadBlob(`/api/backup.zip?secrets=${$("#bk_secrets").checked ? 1 : 0}`, "bumperline-backup.zip"); }
    catch (e) { toast(e.message, true); }
    b.disabled = false; b.textContent = "⬇ Download a backup";
  };
  $("#bk_save").onclick = async () => {
    try { const d = await api("POST", "backups/save", { secrets: $("#bk_secrets").checked }); toast("Backup saved"); load(); }
    catch (e) { toast(e.message, true); }
  };
  $("#bk_upload").onclick = () => $("#bk_file").click();
  $("#bk_file").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f) return;
    toast("Checking the backup…");
    try {
      const d = await api("POST", "backups/upload", undefined, f);
      load();
      restoreDialog(Object.assign({ name: d.name }, d.manifest), true);
    } catch (err) { toast(err.message, true); }
  };
}
function restoreDialog(b, uploaded) {
  const wrap = document.createElement("div");
  wrap.className = "modal-wrap";
  const newer = b.version && BRAND.version && b.version.localeCompare(BRAND.version, undefined, { numeric: true }) > 0;
  wrap.innerHTML = `<div class="card modal" style="width:min(560px,94vw)"><h2>Restore this backup?</h2>
    <p><b>${esc(fmtWhen(b.created))}</b>${b.station ? ` · ${esc(b.station)}` : ""}<br><span class="sub">${esc(bkSummary(b))}</span></p>
    <ul class="sub" style="padding-left:18px;line-height:1.6">
      <li>Replaces this server's settings, channels, bumpers, themes, profiles, logos, branding and fonts with the ones in the backup.</li>
      <li>${b.secrets === false ? "The backup has no passwords or keys, so this server keeps its own media server keys, admin password, map key and YouTube sign-in."
        : "The media server keys, admin password, map key and YouTube sign-in come from the backup too."}</li>
      <li>A backup of how things are right now is saved first, so you can go back.</li>
      <li>The server restarts (about 10 seconds); everyone watching sees a short interruption.</li>
      ${newer ? `<li style="color:var(--red)">This backup was made with a newer version (${esc(b.version)}). Update this server first if anything looks wrong.</li>` : ""}
    </ul>
    <div class="row"><span class="spacer"></span><button class="btn" id="rd_cancel">${uploaded ? "Not now" : "Cancel"}</button>
      <button class="btn primary" id="rd_go">Restore and restart</button></div>
    ${uploaded ? '<p class="sub">Not now keeps the uploaded file in the list below, to restore later.</p>' : ""}</div>`;
  document.body.appendChild(wrap);
  $("#rd_cancel", wrap).onclick = () => wrap.remove();
  $("#rd_go", wrap).onclick = async () => {
    $("#rd_go", wrap).disabled = true;
    let before = null;
    try { before = (await api("GET", "status")).started; } catch { }
    try { await api("POST", `backups/${encodeURIComponent(b.name)}/restore`); }
    catch (e) { $("#rd_go", wrap).disabled = false; return toast(e.message, true); }
    wrap.remove();
    waitForRestart(before, "Restoring the backup and restarting…");
  };
}

// --------------------------------------------------------------------------- connect
async function showConnect() {
  const st = await loadStatus();
  const base = st?.base_url || location.origin;
  const c = (label, url) => `<div class="f" style="margin:8px 0"><span class="sub">${label}</span><div class="copy"><code>${esc(url)}</code><button class="btn small" data-copy="${esc(url)}">Copy</button></div></div>`;
  view.innerHTML = `<h1>Connect apps</h1>
  <p class="sub" style="margin-top:-8px">Watch your channels in Jellyfin, Emby or Plex: each one adds this server as a TV tuner, with the guide.
    (That's separate from where the shows come from, under Settings → Media servers.) If the app runs on another machine, make sure
    <code>${esc(base)}</code> is reachable from it (set the address under Settings if the auto-detected one is wrong).</p><div class="stack pagestack">
  <div class="card"><h2>Jellyfin</h2><ol class="steps">
    <li>In Jellyfin open <b>Dashboard → Live TV</b>.</li>
    <li>Under <b>Tuner Devices</b> click <b>+</b>, choose <b>M3U Tuner</b> and paste:${c("M3U playlist", base + "/iptv/channels.m3u")}</li>
    <li>Leave “Allow hardware transcoding” off if you like — the streams are already H.264/AAC. Save.</li>
    <li>Under <b>TV Guide Data Providers</b> click <b>+</b>, choose <b>XMLTV</b> and paste:${c("XMLTV guide", base + "/iptv/xmltv.xml")}</li>
    <li>Optional: in the XMLTV settings, set <b>Movie categories</b> to <code>Movie</code> so films show up as movies.</li>
    <li>Save, then click <b>Refresh Guide Data</b> (or run the “Refresh Guide” scheduled task).</li></ol>
    <p class="sub">Channels and logos appear in Jellyfin's <b>Live TV</b> section in every app — TV, phone, browser.</p></div>
  <div class="card"><h2>Emby</h2><ol class="steps">
    <li>In Emby open <b>Settings → Live TV</b> (Emby's Live TV may need Emby Premiere).</li>
    <li>Under <b>TV Sources</b> click <b>+</b>, choose <b>M3U Tuner</b> and paste the M3U playlist above. Save.</li>
    <li>Under <b>Guide Data</b> click <b>+</b>, choose <b>XmlTV</b> and paste the XMLTV guide address above. Save, then <b>Refresh Guide Data</b>.</li></ol></div>
  <div class="card"><h2>Plex</h2><ol class="steps">
    <li>In Plex Web open <b>Settings → Live TV &amp; DVR → Set Up Plex DVR</b> (a Plex Pass is needed).</li>
    <li>Plex looks for a tuner; if it doesn't find this one, choose <b>Don't see your HDHomeRun device? Enter its network address manually</b> and enter:${c("Tuner address", base)}</li>
    <li>On the guide step, choose <b>Have an XMLTV guide on your server? Click here to use that instead</b> and enter:${c("XMLTV guide", base + "/iptv/xmltv.xml")}</li>
    <li>Match the channels (they line up by number) and finish.</li></ol></div>
  <div class="card"><h2>📺 On the TV itself (Google TV / Android TV app)</h2>
    <div class="row" style="align-items:flex-start;gap:28px">
      <div class="stack" style="align-items:center;gap:6px"><div class="qr" data-qr="${esc(base + "/app")}"></div><b>TV app</b></div>
      <div style="flex:1;min-width:260px"><p style="margin-top:0">Install the <b>${esc(BRAND.short)}</b> app on a Google TV Streamer, Chromecast with Google TV or any
        Android TV and watch with the <b>TV remote</b>: ▲▼ change channel, OK opens the menu (guide, info, subtitles, skip and more), ◀ last channel, ▶ what's on, Back closes.</p>
        <p>Install instructions and the download: ${c("TV app page", base + "/app")}</p></div></div></div>
  <div class="card"><h2>On your phone</h2>
    <div class="row" style="align-items:flex-start;gap:28px">
      <div class="stack" style="align-items:center;gap:6px"><div class="qr" data-qr="${esc(base + "/remote")}"></div><b>📱 Remote</b>
        <span class="sub" style="max-width:220px;text-align:center">Control a Chromecast: channel and volume rockers, number pad, guide.</span></div>
      <div class="stack" style="align-items:center;gap:6px"><div class="qr" data-qr="${esc(base + "/tv")}"></div><b>▶ Watch</b>
        <span class="sub" style="max-width:220px;text-align:center">Watch on the phone, or cast from it.</span></div>
      <p class="sub" style="flex:1;min-width:220px">Scan with the phone's camera. To keep the remote handy, use the browser's <b>Add to Home screen</b>;
        it then opens full-screen like an app. Your phone must be on the same Wi-Fi as this server.</p></div></div>
  <div class="card"><h2>Other ways to watch</h2>
    ${c("Watch in a browser (channel surfing + guide)", base + "/tv")}
    ${c("Phone remote for casting", base + "/remote")}
    ${c("HDHomeRun emulation (Plex, Emby, Channels DVR)", base)}
    ${c("M3U playlist", base + "/iptv/channels.m3u")}
    <p class="sub">Any IPTV player (VLC, TiviMate, Kodi) can also open the M3U playlist directly.</p></div></div>`;
  $$("[data-copy]").forEach((b) => (b.onclick = () => copy(b.dataset.copy)));
  $$("[data-qr]").forEach((el) => {
    try { const q = qrcode(0, "M"); q.addData(el.dataset.qr); q.make();
      el.innerHTML = q.createSvgTag({ cellSize: 5, margin: 3, scalable: true });
      el.style.cssText = "width:180px;height:180px;background:#fff;border-radius:10px;padding:4px"; } catch (e) { el.textContent = el.dataset.qr; }
  });
}

route();
loadStatus();

// --------------------------------------------------------------------------- help & diagnostics
// the video engine: missing, downloading, or failed (welcome screen and Help)
function ffmpegStrip(st) {
  const f = st && st.ffmpeg;
  if (!f || f.version) return "";
  const i = f.install || {};
  if (i.running) return `<div class="warnbox ffstrip"><span class="spin"></span> <b>Getting ffmpeg, the video engine</b> (once, about 100 MB): ${esc(i.phase || "")}
    ${i.total ? `${Math.round(i.done * 100 / i.total)}%` : ""}<div class="ffbar"><i style="width:${i.total ? Math.round(i.done * 100 / i.total) : 5}%"></i></div></div>`;
  return `<div class="warnbox ffstrip"><b>❌ ffmpeg, the video engine, isn't installed</b>, so channels can't play yet.
    ${i.error ? `<br>The automatic install failed: ${esc(i.error)}` : ""}<br><span class="sub">${esc(f.how || "")}</span>
    ${f.can_install ? `<div class="row" style="margin-top:8px"><button class="btn primary" type="button" onclick="installFfmpeg(this)">Install ffmpeg</button></div>` : ""}</div>`;
}
async function installFfmpeg(btn) {
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Starting…'; }
  try { await api("POST", "diag/fix", { action: "install_ffmpeg" }); } catch (e) { toast(e.message, true); }
  const tick = async () => {
    const st = await loadStatus();
    $$(".ffstrip").forEach((el) => { el.outerHTML = ffmpegStrip(st) || `<div class="warnbox ffstrip">✅ <b>ffmpeg is installed.</b> Channels can play now.</div>`; });
    if (st && st.ffmpeg && st.ffmpeg.install && st.ffmpeg.install.running) setTimeout(tick, 1500);
  };
  setTimeout(tick, 800);
}

const CHECK_ICON = { ok: "ok", warn: "warn", fail: "bad", info: "info" };
async function showHelp(arg) {
  view.innerHTML = `<h1>Help</h1><div class="stack pagestack">
    <div class="card" id="hcheck"><div class="row" style="margin-bottom:6px"><h2 style="margin:0">Setup check</h2><span class="spacer"></span>
      <button class="btn small" id="h_re">Check again</button></div>
      <p class="sub" style="margin-top:0">Bumperline checks the computer it runs on, ffmpeg, where your shows come from, every channel and the network.
        Anything it can fix itself has a button.</p>
      <div id="h_ff"></div><div id="h_sum"><span class="spin"></span> Checking…</div><div id="h_list" class="checklist"></div></div>
    <div class="card"><h2>Ask for help</h2>
      <p>Something not working? Download a diagnostic report and send it to the developer on
        <a href="https://discord.gg/2j7YNsF9xh" target="_blank" rel="noopener">Discord</a>, with a sentence about what's wrong.</p>
      <div class="row"><a class="btn primary" id="h_report" href="/api/diag/report" download>${ic("download")} Download a diagnostic report</a><span class="sub" id="h_rep_note"></span></div>
      <p class="sub">It has the setup check, details of the computer, your settings and channels, ffmpeg's capabilities and the recent logs.
        Passwords, API keys and tokens are replaced by [hidden]; there are no videos, pictures or YouTube sign-in in it.</p>
      <p class="sub">On the computer Bumperline runs on, there's also a control panel at <code>http://127.0.0.1:${(STATUS?.base_url || "").match(/:(\d+)/) ? +(STATUS.base_url.match(/:(\d+)/)[1]) + 1 : 8421}/</code> (the Bumperline shortcut opens it):
        it can start, stop and restart Bumperline, and still works when the server itself won't start.</p></div>
    <div class="card" id="log"><div class="row" style="margin-bottom:8px"><h2 style="margin:0">Log</h2><span class="spacer"></span>
      <select id="h_lvl" aria-label="Which lines"><option value="INFO">Everything</option><option value="WARNING">Warnings and errors</option><option value="ERROR">Errors only</option></select>
      <select id="h_n" aria-label="How many lines"><option>200</option><option selected>500</option><option>2000</option></select>
      <button class="btn small" id="h_logre">Refresh</button></div>
      <pre class="logbox" id="h_log">Loading…</pre></div></div>`;
  const loadLog = async () => {
    try {
      const d = await api("GET", `diag/log?lines=${$("#h_n").value}&level=${$("#h_lvl").value}`);
      const el = $("#h_log");
      el.innerHTML = d.lines.length ? d.lines.map((l) => {
        const c = /\b(ERROR|CRITICAL)\b|Traceback/.test(l) ? "e" : /\bWARNING\b/.test(l) ? "w" : "";
        return c ? `<span class="${c}">${esc(l)}</span>` : esc(l);
      }).join("\n") : "Nothing here.";
      el.scrollTop = el.scrollHeight;
    } catch (e) { $("#h_log").textContent = e.message; }
  };
  const load = async () => {
    $("#h_sum").innerHTML = '<span class="spin"></span> Checking… (up to half a minute when a media server is slow to answer)';
    const st = await loadStatus();
    $("#h_ff").innerHTML = ffmpegStrip(st);
    try {
      const d = await api("GET", "diag/checks");
      loadStatus();          // the header's "things to check" count, as of this check
      const cs = d.checks, bad = cs.filter((c) => c.status === "fail").length, warn = cs.filter((c) => c.status === "warn").length;
      const sum = (bad, warn) => {   // whole sentences, so each one can be translated as it stands
    const p = (n, one, many) => `${n} ${n > 1 ? many : one}`;
    if (bad) return warn ? `<b>${p(bad, "problem", "problems")}</b> to fix and ${p(warn, "thing", "things")} to look at.` : `<b>${p(bad, "problem", "problems")}</b> to fix.`;
    return warn ? `Bumperline works; <b>${p(warn, "thing", "things")}</b> worth a look.` : "<b>Everything looks good.</b>";
  };
      $("#h_sum").innerHTML = `<p>${bad || warn ? "" : "✅ "}${sum(bad, warn)}</p>`;
      const order = { fail: 0, warn: 1, info: 2, ok: 3 };
      const sorted = [...cs].sort((a, b) => order[a.status] - order[b.status]);
      let grp = "";
      $("#h_list").innerHTML = sorted.map((c) => {
        const g = c.status === "ok" ? "Working" : c.status === "info" ? "Good to know" : "Needs attention";
        const head = g !== grp ? `<div class="cgrp">${g}</div>` : ""; grp = g;
        const fix = c.fix ? (c.fix.action ? `<button class="btn small" data-fix="${esc(c.fix.action)}">${esc(c.fix.label)}</button>`
          : `<a class="btn small" href="${esc(c.fix.link)}">${esc(c.fix.label)}</a>`) : "";
        ackDetail[c.id] = c.detail;
        // a warning that's nothing to worry about can be dismissed: it turns green until what it says changes
        const ack = c.status === "warn" || c.status === "info"
          ? `<button class="btn small ghost" data-ack="${esc(c.id)}" title="Hide this until something changes">Dismiss</button>`
          : c.dismissed ? `<button class="btn small ghost" data-unack="${esc(c.id)}" title="Show this again">Undo</button>` : "";
        return `${head}<div class="citem ${c.status}">${ic(CHECK_ICON[c.status])}<div><b>${esc(c.title)}</b> <span class="sub">${esc(c.group)}</span>` +
          `${c.dismissed ? ' <span class="pill">Dismissed</span>' : ""}
          <div class="cd">${esc(c.detail)}</div>${c.status !== "ok" && c.help ? `<div class="ch">${esc(c.help)}</div>` : ""}</div><span class="cacts">${fix}${ack}</span></div>`;
      }).join("");
      $$("[data-ack], [data-unack]", $("#h_list")).forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        const id = b.dataset.ack || b.dataset.unack;
        try { await api("POST", "diag/ack", { id, detail: ackDetail[id], undo: !!b.dataset.unack }); } catch (e) { toast(e.message, true); }
        await load();
      }));
      $$("[data-fix]", $("#h_list")).forEach((b) => (b.onclick = async () => {
        if (b.dataset.fix === "install_ffmpeg") return installFfmpeg(b);
        b.disabled = true;
        try { const r = await api("POST", "diag/fix", { action: b.dataset.fix }); toast(r.message || "Done", r.ok === false); }
        catch (e) { toast(e.message, true); }
        setTimeout(load, 4000);
      }));
    } catch (e) { $("#h_sum").innerHTML = `<p>⚠ The check couldn't run: ${esc(e.message)}</p>`; }
  };
  $("#h_re").onclick = load;
  $("#h_logre").onclick = loadLog; $("#h_lvl").onchange = loadLog; $("#h_n").onchange = loadLog;
  $("#h_report").addEventListener("click", () => { $("#h_rep_note").textContent = "Making it… your browser saves it in a moment (usually in Downloads)."; });
  load(); loadLog();
  if (arg === "log") setTimeout(() => $("#log").scrollIntoView({ behavior: "smooth", block: "start" }), 100);
}
