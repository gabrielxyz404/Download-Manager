// Flow Downloads browser integration: hands browser downloads over to the Flow Downloads app,
// which must be running (it listens on 127.0.0.1:17890).
const APP = "http://127.0.0.1:17890";
// Every request says which extension version is talking, so the app can ask for an update.
const HEADERS = { "X-FlowDL": "1", "X-FlowDL-Ext": chrome.runtime.getManifest().version };
const passThrough = new Set(); // URLs we let the browser download itself

async function isEnabled() {
  const { enabled } = await chrome.storage.local.get({ enabled: true });
  return enabled;
}

async function updateBadge() {
  const on = await isEnabled();
  await chrome.action.setBadgeText({ text: on ? "" : "OFF" });
  await chrome.action.setBadgeBackgroundColor({ color: "#c62828" });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The app restarts itself (in under a second) to free memory; retry briefly so a
// request made at that exact moment is not lost.
async function appAlive(tries = 4) {
  for (let i = 0; i < tries; i++) {
    if (await pingOnce()) return true;
    if (i < tries - 1) await sleep(350);
  }
  return false;
}

// The app is closed: ask the browser to start it (native messaging; the installed app
// registers itself), then wait for it to answer. Never more than one start at a time.
const HOST = "com.flowdownloads.app";
let starting = null;

function startApp(waitMs = 15000) {
  if (!starting) {
    starting = (async () => {
      let missing = false; // the browser does not know the app (not installed / not registered)
      try {
        const port = chrome.runtime.connectNative(HOST);
        port.onDisconnect.addListener(() => { // it ends right away once the app is started
          const err = chrome.runtime.lastError;
          if (err && /not found|forbidden|not allowed|n[ãa]o encontrado/i.test(err.message || "")) missing = true;
        });
        port.onMessage.addListener(() => {});
        port.postMessage({ want: "start" });
      } catch {
        return false;
      }
      const end = Date.now() + waitMs;
      while (Date.now() < end && !missing) {
        if (await pingOnce()) return true;
        await sleep(400);
      }
      return false;
    })().finally(() => setTimeout(() => { starting = null; }, 1000));
  }
  return starting;
}

async function appAliveOrStart() {
  if (await appAlive()) return true;
  return startApp();
}

// The app and this extension share a secret key. The app keeps it in a file only this user
// can read; the extension gets it from the browser's native messaging (which only starts the
// program this user installed, and only for this extension). Every request carries it, so no
// other program or user of this computer can command the app; and before anything is sent,
// the app proves it has it (HMAC of a random value), so nothing - cookies above all - goes to
// another program that took the app's port.
let appKey = null;
let verifiedAt = 0;
let pingInfo = null; // the last /ping answer of the real app

async function loadKey(fresh = false) {
  if (!fresh && appKey) return appKey;
  if (!fresh) {
    const { appKey: kept } = await chrome.storage.session.get("appKey");
    if (kept) return (appKey = kept);
  }
  try {
    const r = await chrome.runtime.sendNativeMessage(HOST, { want: "key" });
    if (r && typeof r.key === "string" && r.key.length >= 20) {
      appKey = r.key;
      await chrome.storage.session.set({ appKey });
      return appKey;
    }
  } catch {}
  return null;
}

async function hmacHex(key, text) {
  const enc = new TextEncoder();
  const k = await crypto.subtle.importKey("raw", enc.encode(key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(text)));
  return Array.from(sig, (b) => b.toString(16).padStart(2, "0")).join("");
}

async function pingOnce() {
  try {
    const nonce = crypto.randomUUID();
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 800);
    const r = await fetch(APP + "/ping", { headers: { ...HEADERS, "X-FlowDL-Nonce": nonce }, signal: ctrl.signal });
    clearTimeout(timer);
    if (!r.ok) return false;
    const info = await r.json();
    for (const fresh of [false, true]) { // (the key may have changed: ask for it once more)
      const key = await loadKey(fresh);
      if (!key) return false;
      if (typeof info.proof === "string" && info.proof === await hmacHex(key, nonce)) {
        verifiedAt = Date.now();
        pingInfo = info;
        return true;
      }
    }
    return false; // something answers on the app's port, but it is not the app
  } catch {
    return false;
  }
}

// Headers for a request to the app: only after the app proved itself in the last seconds.
async function authHeaders(extra = {}) {
  if (!appKey || Date.now() - verifiedAt > 20000) {
    if (!(await pingOnce())) return null;
  }
  return { ...HEADERS, "X-FlowDL-Key": appKey, ...extra };
}

async function postApp(path, payload, tries = 4) {
  for (let i = 0; i < tries; i++) {
    try {
      const headers = await authHeaders({ "Content-Type": "application/json" });
      if (!headers) return false;
      const r = await fetch(APP + path, { method: "POST", headers, body: JSON.stringify(payload) });
      if (r.status === 403) verifiedAt = 0; // (a new key: check again next time)
      return r.ok;
    } catch {
      if (i < tries - 1) await sleep(350);
    }
  }
  return false;
}

let lastFailure = ""; // why the last request to the app failed (shown in the popup)

async function postJson(path, payload, tries = 4) {
  for (let i = 0; i < tries; i++) {
    try {
      const headers = await authHeaders({ "Content-Type": "application/json" });
      if (!headers) {
        lastFailure = "a app não respondeu com a chave certa (reinstale ou abra o Flow Downloads)";
        return null;
      }
      const r = await fetch(APP + path, { method: "POST", headers, body: JSON.stringify(payload) });
      if (r.status === 403) verifiedAt = 0;
      lastFailure = r.ok ? "" : `a app respondeu ${r.status} a ${path}`;
      return r.ok ? await r.json() : null;
    } catch (e) {
      lastFailure = `pedido ${path} falhou: ${e && e.message ? e.message : e}`;
      if (i < tries - 1) await sleep(350);
    }
  }
  return null;
}

// Downloads the user wants the browser to keep: Alt+click on a link (bypass.js), or the popup's
// "next download stays in the browser". Kept in session storage: the worker may sleep meanwhile.
const BYPASS_MS = 15000;

async function bypassed(urls) {
  const { bypass = {}, bypassNext = 0 } = await chrome.storage.session.get(["bypass", "bypassNext"]);
  const now = Date.now();
  if (bypassNext > now) {
    await chrome.storage.session.set({ bypassNext: 0 }); // only the next one
    return "o próximo download ficou no navegador (pedido no menu)";
  }
  if (urls.some((u) => u && bypass[u] > now - BYPASS_MS)) return "Alt+clique: o navegador baixa sozinho";
  return null;
}

async function rememberBypass(url) {
  const { bypass = {} } = await chrome.storage.session.get("bypass");
  const now = Date.now();
  for (const k of Object.keys(bypass)) if (bypass[k] < now - BYPASS_MS) delete bypass[k];
  bypass[url] = now;
  await chrome.storage.session.set({ bypass });
}

// What happened to the last download the extension saw, shown in the popup: when something
// does not work on a user's computer, this says where it stopped.
async function note(name, text) {
  try {
    const ev = { at: Date.now(), name: name || "", text };
    await chrome.storage.local.set({ lastEvent: ev });
    // Through the same queue as every other stored list: two downloads noted at the same
    // moment must not overwrite each other.
    await updateStored("recent", (r) => {
      // The same download noted again (e.g. "a confirmar…" then "baixado ✔"): replace, not add.
      const rest = (r.items || []).filter((e) => !ev.name || e.name !== ev.name || ev.at - e.at > 120000);
      r.items = [ev, ...rest].slice(0, 5);
    });
  } catch {}
}
// Addresses may carry old-style (Latin-1) accents such as %E7, which decodeURIComponent
// rejects: never let a name for the popup stop a download from being taken.
function safeDecode(text) {
  try { return decodeURIComponent(text); } catch {}
  try { return unescape(text); } catch {}
  return text;
}
const shortName = (url, name) => (name || safeDecode(url.split("?")[0].split("/").pop() || url)).slice(0, 80);

// ------------------------------------------------------------------ watched requests
// What the browser really sent: its method (a form's POST cannot be repeated by the app) and
// the Cookie header each site actually got. Kept for a minute, in memory only.
const seen = new Map(); // url -> { method, cookie, time }
const SEEN_MS = 60000;

// ------------------------------------------------------------------ media on the page
// Videos and audio the open pages play or load, listed in the popup ("Nesta página"). Only
// whole files and stream playlists: the small pieces a stream is made of are left out, and
// sites like YouTube (whose videos come in pieces) are handled by "Escolher qualidade".
const MEDIA_MAX = 20;
const STREAM_PIECES = /\.(ts|m4s|aac|m4a\.part)(\?|$)/i;
const PIECE_HOSTS = /(^|\.)(googlevideo\.com|fbcdn\.net|cdninstagram\.com)$/i;

function mediaKind(url, mime) {
  const path = url.split("?")[0].toLowerCase();
  if (/mpegurl/.test(mime) || path.endsWith(".m3u8")) return "hls";
  if (/dash\+xml/.test(mime) || path.endsWith(".mpd")) return "dash";
  if (STREAM_PIECES.test(url) || /mp2t|iso.segment/.test(mime)) return null;
  if (mime.startsWith("video/") || /\.(mp4|webm|mkv|mov|m4v|ogv|flv)$/.test(path)) return "video";
  if (mime.startsWith("audio/") || /\.(mp3|ogg|opus|wav|flac|m4a)$/.test(path)) return "audio";
  return null;
}

async function rememberMedia(details) {
  if (details.tabId < 0 || details.statusCode >= 400) return;
  let host = "";
  try { host = new URL(details.url).hostname; } catch { return; }
  if (PIECE_HOSTS.test(host) || details.url.startsWith(APP)) return;
  const header = (n) => (details.responseHeaders || []).find((h) => h.name.toLowerCase() === n);
  const mime = ((header("content-type") || {}).value || "").split(";")[0].trim().toLowerCase();
  const kind = mediaKind(details.url, mime);
  if (!kind) return;
  let size = 0;
  const range = (header("content-range") || {}).value || "";
  const m = /\/(\d+)\s*$/.exec(range);
  if (m) size = +m[1];
  else size = +((header("content-length") || {}).value || 0);
  if ((kind === "video" || kind === "audio") && size && size < 200 * 1024) return; // previews, sounds, ads
  const key = "media_" + details.tabId;
  const { [key]: list = [] } = await chrome.storage.session.get(key);
  const base = details.url.replace(/([?&])(range|bytestart|byteend|rn|rbuf)=[^&]*/g, "$1");
  const item = { url: details.url, base, kind, mime, size, time: Date.now() };
  const kept = list.filter((x) => x.base !== base);
  kept.unshift(item);
  await chrome.storage.session.set({ [key]: kept.slice(0, MEDIA_MAX) });
}

chrome.webRequest.onHeadersReceived.addListener(
  (d) => { rememberMedia(d).catch(() => {}); },
  { urls: ["<all_urls>"], types: ["media", "xmlhttprequest", "other", "object"] },
  ["responseHeaders"]
);

// A new page in the tab: its list starts empty.
chrome.tabs.onUpdated.addListener((tabId, info) => {
  if (info.url) chrome.storage.session.remove("media_" + tabId);
});
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove("media_" + tabId));

// Headers the app repeats exactly as the browser sent them (protected sites compare them).
const BROWSER_HEADERS = ["accept", "sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform", "sec-fetch-dest",
                         "sec-fetch-mode", "sec-fetch-site", "sec-fetch-user", "upgrade-insecure-requests", "dnt"];

// Forms (POST) that may produce a file: their body, so the app can send the same request.
// Only simple forms (fields or raw data, up to 1 MB): uploads stay with the browser. Kept
// for a minute, in memory only, never in private windows.
const forms = new Map(); // url -> { body_b64, time }
const FORM_MAX = 1000000;

function toBase64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

function rememberForm(details) {
  if (details.method !== "POST" || details.incognito || !details.requestBody) return;
  const rb = details.requestBody;
  let bytes = null;
  if (rb.formData) {
    // (Chromium gives the fields of both kinds of form here; only the plain kind can be
    // rebuilt exactly - multipart forms are marked by their content type later.)
    const params = new URLSearchParams();
    for (const [k, values] of Object.entries(rb.formData)) for (const v of values) params.append(k, v);
    bytes = new TextEncoder().encode(params.toString());
  } else if (rb.raw && rb.raw.every((p) => p.bytes)) {
    const parts = rb.raw.map((p) => new Uint8Array(p.bytes));
    const total = parts.reduce((n, p) => n + p.length, 0);
    if (total > FORM_MAX) return;
    bytes = new Uint8Array(total);
    let at = 0;
    for (const p of parts) { bytes.set(p, at); at += p.length; }
  }
  if (!bytes || bytes.length > FORM_MAX) return;
  forms.delete(details.url);
  forms.set(details.url, { body_b64: toBase64(bytes), raw: !rb.formData, time: Date.now() });
  if (forms.size > 50) forms.delete(forms.keys().next().value);
}

chrome.webRequest.onBeforeRequest.addListener(
  rememberForm, { urls: ["http://*/*", "https://*/*"], types: ["main_frame", "sub_frame"] }, ["requestBody"]
);

function formFor(url) {
  const f = forms.get(url);
  return f && Date.now() - f.time < SEEN_MS ? f : null;
}

function remember(details) {
  const header = (name) => (details.requestHeaders || []).find((h) => h.name.toLowerCase() === name);
  const cookie = header("cookie"), ua = header("user-agent"), lang = header("accept-language");
  const ctype = header("content-type"), origin = header("origin");
  const hdrs = {};
  for (const h of details.requestHeaders || []) {
    if (BROWSER_HEADERS.includes(h.name.toLowerCase()) && h.value) hdrs[h.name.toLowerCase()] = h.value;
  }
  seen.delete(details.url); // re-added at the end: the map stays in order of age (oldest first)
  seen.set(details.url, { method: details.method, cookie: cookie ? cookie.value : null,
                          ua: ua ? ua.value : null, lang: lang ? lang.value : null, hdrs,
                          ctype: ctype ? ctype.value : "", origin: origin ? origin.value : "", time: Date.now() });
  if (seen.size > 300) {
    const old = Date.now() - SEEN_MS;
    for (const [k, v] of seen) if (v.time < old || seen.size > 300) seen.delete(k);
  }
}

chrome.webRequest.onSendHeaders.addListener(
  remember,
  { urls: ["<all_urls>"], types: ["main_frame", "sub_frame", "other", "xmlhttprequest"] },
  ["requestHeaders", "extraHeaders"] // extraHeaders: needed to see the Cookie header
);

function seenFor(url) {
  const r = seen.get(url);
  return r && Date.now() - r.time < SEEN_MS ? r : null;
}

const hostOf = (url) => { try { return new URL(url).hostname.toLowerCase(); } catch { return ""; } };

// The Cookie header for each site involved: the link's site and the site it led to.
async function cookiesByHost(urls) {
  const out = {};
  for (const u of urls) {
    const host = hostOf(u);
    if (!host || out[host]) continue;
    const r = seenFor(u);
    if (r && r.cookie !== null) {
      out[host] = r.cookie; // exactly what the browser sent
      continue;
    }
    try { // not watched (e.g. the extension was asleep): ask the browser's cookie store
      const list = await chrome.cookies.getAll({ url: u });
      if (list.length) out[host] = list.map((c) => `${c.name}=${c.value}`).join("; ");
    } catch {}
  }
  return out;
}

// Hand a download to the app. It downloads with many connections; the browser then shows
// the same download in its list (it receives the bytes from the app as they arrive).
// ``url`` is the link the download started from; ``finalUrl`` where it led (often a
// short-lived signed address): the app uses the latter, and the link to get a fresh one.
// ``original``: the browser's own download of this file, paused while the app checks that
// the site lets it download (null when there is none, e.g. the right-click menu).
async function sendToApp(url, filename, referrer, finalUrl = "", original = null, received = null, form = null) {
  const cookies_by_host = await cookiesByHost([url, finalUrl || url]);
  const watched = (form ? seenFor(url) : null) || seenFor(finalUrl || url) || seenFor(url) || {};
  const res = await postJson("/add", {
    url, final_url: finalUrl && finalUrl !== url ? finalUrl : "", filename, referrer,
    cookies_by_host, mirror: true,
    // the browser's identity, exactly as sent to the site (Cloudflare & co. check it)
    user_agent: watched.ua || navigator.userAgent,
    accept_language: watched.lang || (navigator.languages || []).join(","),
    browser_headers: watched.hdrs || {},
    // what the browser itself is receiving: the app checks it gets the same file
    browser_size: received ? received.size : 0,
    browser_type: received ? received.type : "",
    // a file made by a form: the app sends the same POST (see formFor)
    ...(form ? { method: "POST", body_b64: form.body_b64, content_type: form.type, origin: form.origin } : {}),
  });
  if (!res) return false;
  if (original) original.rid = res.rid;
  if (original && original.cancelled && res.rid) { // cancelled while it was being sent
    await postApp("/control", { rid: res.rid, action: "cancel" });
    return true;
  }
  if (res.rid) showInBrowser(res.rid, original); // not awaited: may wait for the user's confirmation
  return true;
}

// The browser's own downloads paused while the app checks it can take them over.
const waitingOriginals = new Map(); // download id -> original

async function dropOriginal(original) {
  if (!original) return;
  waitingOriginals.delete(original.id); // our own cancel below is not the user's
  try { await chrome.downloads.cancel(original.id); } catch {}
  try { await chrome.downloads.erase({ id: original.id }); } catch {}
}

// Storage changes made one after another (two downloads finishing together must not
// overwrite each other's entries).
let storageQueue = Promise.resolve();
function updateStored(key, change) {
  storageQueue = storageQueue.then(async () => {
    const { [key]: value = {} } = await chrome.storage.local.get(key);
    change(value);
    await chrome.storage.local.set({ [key]: value });
  }).catch(() => {});
  return storageQueue;
}

// The browser may stop and restart this extension's background work at any time (after ~30 s
// without activity, or when it is updated). What we wait for is kept on disk, so a restart
// picks it up again instead of leaving the browser's download paused forever.
async function showInBrowser(rid, original = null, since = Date.now()) {
  if (original) {
    waitingOriginals.set(original.id, original);
    await updateStored("waits", (w) => { w[original.id] = { rid, url: original.url, label: original.label, since }; });
    // The browser may stop this background work while it waits, and a paused download sends no
    // event that would wake it again: an alarm does, every 30 s, until nothing is waiting.
    chrome.alarms.create(WAKE_ALARM, { periodInMinutes: 0.5 });
  }
  try {
    await waitForApp(rid, original, since);
  } finally {
    if (original) {
      waitingOriginals.delete(original.id);
      await updateStored("waits", (w) => { delete w[original.id]; });
    }
  }
}

const WAKE_ALARM = "flowdl-waits";
chrome.alarms.onAlarm.addListener((a) => { if (a.name === WAKE_ALARM) resumeWaits().catch(() => {}); });

async function resumeWaits() {
  const { waits = {} } = await chrome.storage.local.get("waits");
  if (!Object.keys(waits).length) { chrome.alarms.clear(WAKE_ALARM); return; }
  for (const [key, w] of Object.entries(waits)) {
    const id = +key;
    if (waitingOriginals.has(id)) continue;
    const [item] = await chrome.downloads.search({ id });
    if (!item || item.state !== "in_progress") {
      await updateStored("waits", (all) => { delete all[key]; });
      continue;
    }
    const original = { id, url: w.url, label: w.label, paused: !!item.paused, rid: w.rid };
    showInBrowser(w.rid, original, w.since || Date.now()); // not awaited: carries on in the background
  }
}
resumeWaits().catch(() => {});

const WAIT_LIMIT_MS = 30 * 60 * 1000; // up to 30 min waiting for "Baixar agora" in the app

async function waitForApp(rid, original, since = Date.now()) {
  while (Date.now() - since < WAIT_LIMIT_MS) {
    chrome.runtime.getPlatformInfo(() => {}); // keeps this service worker awake while we wait
    if (original && original.cancelled) { // cancelled in the browser meanwhile: the app stops too
      await postApp("/control", { rid, action: "cancel" });
      return;
    }
    let st = null;
    try {
      const headers = await authHeaders();
      if (!headers) throw new Error("app"); // (not there now: try again in a moment)
      const r = await fetch(`${APP}/request/${encodeURIComponent(rid)}`, { headers }); // answers within a few s
      if (!r.ok) {
        if (original) await giveBack(original, `a app respondeu ${r.status}`);
        return;
      }
      st = await r.json();
    } catch {
      await sleep(1000);
      continue;
    }
    if (original && original.cancelled) {
      await postApp("/control", { rid, action: "cancel" });
      return;
    }
    if (st.state === "started" && !st.stream) { // the app keeps the file (not shown in the browser's list)
      await dropOriginal(original);
      if (original) await note(original.label, "baixado pela app ✔ (guardado pela app)");
      return;
    }
    if (st.state === "started" && !/^\/stream\/[A-Za-z0-9_-]+$/.test(String(st.stream))) {
      if (original) await giveBack(original, "resposta estranha da app");
      return;
    }
    if (st.state === "started") { // the app is receiving the file: the browser shows the app's copy
      // The name the browser had for it (chosen in its "Save as" window, when it asks): the
      // app's copy keeps it, and the browser must not ask a second time where to save it
      // (seen: with "ask where to save each file" on, Brave asked twice for one download).
      let name = "";
      if (original) {
        try {
          const [it] = await chrome.downloads.search({ id: original.id });
          name = it && it.filename ? it.filename.split(/[\\/]/).pop() : "";
        } catch {}
      }
      await dropOriginal(original);
      // Noted BEFORE the browser starts it: a tiny file may finish before download() returns.
      await updateStored("streams", (m) => { m[st.stream] = rid; });
      const opts = { url: APP + st.stream, conflictAction: "uniquify", saveAs: false };
      let id;
      try {
        id = await chrome.downloads.download(name ? { ...opts, filename: name } : opts);
      } catch { // a name the browser will not take as it is: the app's own name instead
        id = await chrome.downloads.download(opts);
      }
      await updateStored("mirrors", (m) => { m[id] = rid; });
      if (original) await note(original.label, "baixado pela app ✔");
      return;
    }
    if (st.state === "failed") { // the site refused the app: the browser carries on by itself
      if (original) await giveBack(original, st.error || "o site recusou");
      return;
    }
    if (st.state !== "waiting") { // cancelled in the app, or "download later" (app only)
      await dropOriginal(original);
      return;
    }
  }
  await postApp("/control", { rid, action: "cancel" }); // the app must not start it later too
  if (original) await giveBack(original, "a app não começou a tempo");
}

// The app could not download it: the browser's own download continues where it was.
async function giveBack(original, reason) {
  waitingOriginals.delete(original.id);
  const [now] = await chrome.downloads.search({ id: original.id });
  if (now && now.state === "complete") { // the browser already finished it meanwhile: nothing to do
    await note(original.label, "o Brave baixou sozinho: a app não conseguiu (" + reason + ")");
    return;
  }
  try {
    if (original.paused || (now && now.paused)) await chrome.downloads.resume(original.id);
  } catch {
    if (!now || now.state === "interrupted") { // only if it really stopped: start it again
      passThrough.add(original.url);
      chrome.downloads.download({ url: original.url });
    }
  }
  await note(original.label, "o Brave baixou sozinho: a app não conseguiu (" + reason + ")");
}

// Which app download a browser download shows. Kept on disk (survives a browser restart,
// when an interrupted download is resumed), and found from its address if the id was not
// written yet.
async function mirrorOf(downloadId) {
  await storageQueue;
  const { mirrors = {}, streams = {} } = await chrome.storage.local.get(["mirrors", "streams"]);
  if (mirrors[downloadId]) return mirrors[downloadId];
  const [item] = await chrome.downloads.search({ id: downloadId });
  const url = item ? (item.finalUrl || item.url || "") : "";
  if (!url.startsWith(APP + "/stream/")) return null;
  return streams[url.slice(APP.length).split("?")[0]] || null;
}

async function forgetMirror(downloadId) {
  const [item] = await chrome.downloads.search({ id: downloadId });
  const path = item ? (item.finalUrl || item.url || "").slice(APP.length).split("?")[0] : "";
  await updateStored("mirrors", (m) => { delete m[downloadId]; });
  if (path) await updateStored("streams", (m) => { delete m[path]; });
}

// The browser's buttons control the app's download: pause, resume, cancel; when the
// browser has saved the file, the app removes its temporary copy.
chrome.downloads.onChanged.addListener(async (delta) => {
  const waiting = waitingOriginals.get(delta.id);
  if (waiting && delta.error && delta.error.current === "USER_CANCELED") {
    waiting.cancelled = true; // the user cancelled while the app was checking: do not bring it back
    waitingOriginals.delete(delta.id);
    if (waiting.rid) await postApp("/control", { rid: waiting.rid, action: "cancel" });
    await note(waiting.label, "cancelado no navegador");
    return;
  }
  const rid = await mirrorOf(delta.id);
  if (!rid) return;
  if (delta.state && delta.state.current === "complete") {
    const [item] = await chrome.downloads.search({ id: delta.id });
    await postApp("/mirror-done", { rid, path: item ? item.filename : "" });
    await forgetMirror(delta.id);
  } else if (delta.error && delta.error.current === "USER_CANCELED") {
    await postApp("/control", { rid, action: "cancel" });
    await forgetMirror(delta.id);
  } else if (delta.paused) {
    await postApp("/control", { rid, action: delta.paused.current ? "pause" : "resume" });
  }
});

// The right-click entry. Made again each time the extension starts (not only when it is
// installed), so it is there even if the browser lost it, e.g. after the files were updated.
function setupMenu() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "flowdl-download",
      title: "Baixar com Flow Downloads",
      contexts: ["link", "image", "video", "audio"],
    }, () => void chrome.runtime.lastError);
  });
}
setupMenu();
chrome.runtime.onInstalled.addListener(() => {
  setupMenu();
  updateBadge();
});
chrome.runtime.onStartup.addListener(updateBadge);

// Messages from the popup (toolbar button).
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // Pages' content scripts (bypass.js) may only say "keep this link in the browser"; every
  // other message must come from this extension's own pages (the popup, also when opened in a
  // tab). A content script's sender.url is the web page's address, never one of ours.
  if (!msg || typeof msg !== "object" || sender.id !== chrome.runtime.id) return false;
  const fromPopup = typeof sender.url === "string" && sender.url.startsWith(chrome.runtime.getURL(""));
  if (!fromPopup && msg.type !== "bypass") return false;
  if (msg.type === "bypass" && typeof msg.url !== "string") return false;
  (async () => {
    if (msg.type === "status") {
      const app = await appAlive(2);
      let extensionOk = true;
      if (app && pingInfo) extensionOk = pingInfo.extension_ok !== false;
      sendResponse({ enabled: await isEnabled(), app, extensionOk });
    } else if (msg.type === "bypass") { // Alt+click on a link (bypass.js)
      await rememberBypass(msg.url);
      sendResponse({ ok: true });
    } else if (msg.type === "bypassNext") { // popup: the next download stays in the browser
      await chrome.storage.session.set({ bypassNext: msg.on ? Date.now() + 120000 : 0 });
      sendResponse({ ok: true });
    } else if (msg.type === "site") { // popup: capture on this site, or not
      const payload = { host: msg.host };
      if (typeof msg.skip === "boolean") payload.skip = msg.skip;
      sendResponse((await postJson("/site", payload, 2)) || { ok: false });
    } else if (msg.type === "toggle") {
      await chrome.storage.local.set({ enabled: !!msg.enabled });
      await updateBadge();
      sendResponse({ ok: true });
    } else if (msg.type === "show") {
      if (!(await appAlive(1))) await startApp(); // closed: start it first
      sendResponse({ ok: await postApp("/show", {}) });
    } else if (msg.type === "pageMedia") { // popup: what this page played / loaded
      const { ["media_" + msg.tabId]: list = [] } = await chrome.storage.session.get("media_" + msg.tabId);
      sendResponse({ media: list });
    } else if (msg.type === "getMedia") { // popup: download one of them
      await appAliveOrStart();
      const m = msg.media;
      let ok;
      if (m.kind === "video" || m.kind === "audio") { // a whole file: straight to the app
        const cookies_by_host = await cookiesByHost([m.url, msg.page]);
        ok = !!(await postJson("/add", { url: m.url, filename: "", referrer: msg.page, cookies_by_host,
                                          user_agent: navigator.userAgent }));
      } else { // a stream (HLS / DASH): the app's video window takes it (yt-dlp joins the pieces)
        let cookie_jar = [];
        try { cookie_jar = await chrome.cookies.getAll({ url: msg.page }); } catch {}
        ok = await postApp("/video", { page: msg.page, title: msg.title || "",
                                       media: [{ url: m.url, mime: m.mime, size: m.size, hls: true }], cookie_jar });
      }
      sendResponse({ ok });
    } else if (msg.type === "video") {
      let cookie_jar = [];
      try {
        cookie_jar = await chrome.cookies.getAll({ url: msg.url });
      } catch {}
      sendResponse({ ok: await postApp("/video", { page: msg.url, title: "", media: [], cookie_jar }) });
    }
  })();
  return true; // async response
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.srcUrl;
  if (!url) return;
  await appAliveOrStart();
  if (await sendToApp(url, "", info.pageUrl || (tab && tab.url) || "")) {
    await note(shortName(url), "enviado à app (botão direito)");
  } else {
    await note(shortName(url), "botão direito: não consegui enviar à app — " + (lastFailure || "app fechada"));
  }
});

chrome.downloads.onCreated.addListener(async (item) => {
  try {
    await handleDownload(item);
  } catch (e) { // never fail silently: say what went wrong (the browser keeps the download)
    await note(shortName(item.finalUrl || item.url || "", ""), "erro na extensão: " + (e && e.message ? e.message : e));
  }
});

async function handleDownload(item) {
  const url = item.url; // the link the download started from
  const finalUrl = item.finalUrl || item.url; // where it led after redirects
  if (finalUrl.startsWith(APP) || url.startsWith(APP)) return; // the browser's copy of an app download
  const label = shortName(finalUrl, item.filename ? item.filename.split(/[\\/]/).pop() : "");
  if (!/^https?:/i.test(finalUrl)) { // (FTP stays with the browser: the app speaks HTTP only)
    const scheme = finalUrl.split(":")[0].toLowerCase();
    return note(label, scheme === "ftp" ? "deixado ao navegador: para FTP use o botão direito → Baixar com Flow Downloads"
                                        : "deixado ao navegador: o ficheiro foi criado pela própria página (" + scheme + ":)");
  }
  if (passThrough.delete(url) || passThrough.delete(finalUrl)) return;
  if (item.byExtensionId && item.byExtensionId !== chrome.runtime.id) {
    // Started by another extension (it may need the file itself, or made it in the browser):
    // never taken over.
    return note(label, "deixado ao navegador: pedido por outra extensão");
  }
  if (item.incognito) { // private window: nothing of it goes to the app's list or history
    return note(label, "deixado ao navegador: janela privada");
  }
  const bypass = await bypassed([url, finalUrl]);
  if (bypass) return note(label, "deixado ao navegador: " + bypass);
  const watched = seenFor(url) || seenFor(finalUrl);
  let form = null, sendUrl = url;
  const landed = finalUrl !== url ? seenFor(finalUrl) : null;
  if (watched && watched.method !== "GET" && landed && landed.method === "GET") {
    // The form led to an ordinary address: that one is downloaded (the form is not sent again).
    sendUrl = finalUrl;
  } else if (watched && watched.method !== "GET") {
    // A form: the app repeats it only when it is a plain one the extension saw whole.
    const f = watched.method === "POST" ? formFor(url) : null;
    const type = (watched.ctype || "").toLowerCase();
    const plain = f && (f.raw ? !type.startsWith("multipart/") : type.startsWith("application/x-www-form-urlencoded"));
    if (!plain) {
      return note(label, "deixado ao navegador: veio de um formulário que a app não pode repetir (" + watched.method + ")");
    }
    form = { body_b64: f.body_b64, type: watched.ctype, origin: watched.origin || "" };
  }
  if (!(await isEnabled())) return note(label, "deixado ao navegador: a captura está desligada");
  // Pause (not cancel) the browser's download right away: it is only dropped once the app is
  // really receiving the file. If the app cannot start, or will not take it, or the site
  // refuses the app (a link valid only once, a login or a protection page...), the browser
  // simply carries on from where it was: never worse than without the app.
  const original = { id: item.id, url, label, paused: false };
  try {
    await chrome.downloads.pause(item.id);
    original.paused = true;
  } catch {}
  waitingOriginals.set(item.id, original); // a cancel in the browser from now on is noticed
  const resumeOriginal = async () => {
    waitingOriginals.delete(item.id);
    if (original.cancelled) return; // the user cancelled it meanwhile: leave it cancelled
    if (original.paused) {
      try { await chrome.downloads.resume(item.id); } catch {}
    }
  };
  if (!(await appAlive())) {
    // Closed: the browser starts it (it waits paused meanwhile, so nothing is lost or doubled).
    if (!(await startApp())) {
      await resumeOriginal();
      return note(label, "deixado ao navegador: a app está fechada e não arrancou");
    }
  }
  // Ask before taking it: only the file types / sites chosen in the app (an older app that
  // does not know this question answers nothing useful: then take it, as before).
  const verdict = await postJson("/check", {
    url, final_url: finalUrl, filename: item.filename ? item.filename.split(/[\\/]/).pop() : "",
    mime: item.mime || "", referrer: item.referrer || "",
    size: item.totalBytes > 0 ? item.totalBytes : (item.fileSize > 0 ? item.fileSize : 0),
  }, 2);
  if (verdict && verdict.capture === false) {
    await resumeOriginal();
    const why = verdict.reason || "tipo fora da lista da app ou site ignorado";
    return note(label, `deixado ao navegador: ${why}` + (why.startsWith("tipo") ? ` (${item.mime || "tipo desconhecido"})` : ""));
  }
  const checkProblem = verdict ? "" : lastFailure;
  const [now] = await chrome.downloads.search({ id: item.id });
  if (now && now.state === "complete") { // too small / too fast: the browser already has it
    waitingOriginals.delete(item.id);
    return note(label, "o navegador já o tinha terminado");
  }

  if (original.cancelled) return; // cancelled in the browser while the app was being asked
  const name = item.filename ? item.filename.split(/[\\/]/).pop() : "";
  const received = { size: item.totalBytes > 0 ? item.totalBytes : 0, type: item.mime || "" };
  if (!(await sendToApp(sendUrl, name, item.referrer || "", finalUrl, original, received, form))) {
    await resumeOriginal();
    return note(label, "o Brave baixou sozinho: não consegui enviar à app — " +
                (lastFailure || checkProblem || "sem resposta"));
  }
  await note(label, "enviado à app, a confirmar…");
}
