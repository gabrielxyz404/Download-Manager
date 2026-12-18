// End-to-end test: real Chromium + the browser extension + the real Flow Downloads app.
//
// Needs: Node + Playwright (with Chromium), xdotool, a display (run under xvfb-run on Linux),
// optionally ffmpeg + yt-dlp for the video step.
//   APP_PY=python3 xvfb-run -a node tests/e2e/extension.e2e.js
const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const { spawn, spawnSync } = require("child_process");
const { registerKeyHost } = require("./keyhost");

const ROOT = path.resolve(__dirname, "..", "..");
const EXT = path.join(ROOT, "browser-extension");
const APP_PY = process.env.APP_PY || "python3";
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "flowdl-e2e-"));
const CFG = path.join(WORK, "cfg");
const DL = path.join(WORK, "dl");
const BROWSER_DL = path.join(WORK, "browser-dl");
const APP = "http://127.0.0.1:17890";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];

function check(name, ok, detail = "") {
  results.push(ok);
  console.log(`${ok ? "✔" : "✘"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok && process.env.FLOWDL_DEBUG) { // diagnosis: the app writes where its threads are
    spawnSync("pkill", ["-USR1", "-f", "flowdl.service import run"]);
    spawnSync("pkill", ["-USR1", "-f", "Flow Downloads.pyw"]);
  }
}

// ------------------------------------------------------------------ test web site
const BIG = crypto.randomBytes(3_000_000);
let clip = null;
const clipPath = path.join(WORK, "clip.mp4");
if (spawnSync("ffmpeg", ["-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25",
  "-f", "lavfi", "-i", "sine", "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
  "-shortest", clipPath]).status === 0) clip = fs.readFileSync(clipPath);

const cookiesSeen = [];
const redirSeen = [];
const cdnSeen = [];
const appMethods = [];
let browserUA = "", browserCH = "", onceUsed = false, pageUsed = false, slowStartUsed = false;
const onceSeen = [], uaSeen = [];
const links = ["relatorio", "lento", "cancelar", "confirmado", "naoquero", "menu", "off", "fechado",
               "altclique", "proximo", "ignorado", "abreapp"]
  .map((n) => `<a id="${n}" href="/${["lento", "cancelar", "abreapp"].includes(n) ? "slow" : "files"}/${n}.zip">${n}</a>`).join(" ");
// Files arrive at a real-internet pace (~4 MB/s), not instantly: a download the browser has
// already finished is left with it (nothing to speed up), as it should be.
function sendPaced(res, body) {
  let i = 0;
  const tick = () => {
    if (res.destroyed) return;
    if (i >= body.length) return res.end();
    res.write(body.subarray(i, i + 65536)); i += 65536; setTimeout(tick, 15);
  };
  tick();
}

const postBodies = [];
const site = http.createServer((req, res) => {
  if (req.method === "POST" && req.body === undefined) { // a form: its fields first
    const parts = [];
    req.on("data", (c) => parts.push(c));
    req.on("end", () => {
      req.body = Buffer.concat(parts).toString();
      postBodies.push(`${req.url} ${req.body} ${req.headers["content-type"] || ""} ${req.headers.origin || ""}`);
      site.emit("request", req, res);
    });
    return;
  }
  if (req.url === "/") { // the browser's identity
    browserUA = req.headers["user-agent"] || "";
    browserCH = req.headers["sec-ch-ua"] || "";
  }
  if (req.url === "/") {
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Set-Cookie": "sessao=abc123; Path=/" });
    return res.end(links + ' <a id="cdn" href="/redir/cdn.zip">cdn</a> <a id="notas" href="/files/notas.txt">notas</a> <a id="semnome" href="/get?id=7">semnome</a> <a id="relatorio2" href="/files/relatorio2.zip">relatorio2</a> <a id="acento" href="/files/Atualiza%E7%E3o_FC27.zip">acento</a> <a id="umavez" href="/once/mod_umavez.zip">umavez</a> <a id="cloudflare" href="/ua/protegido.zip">cloudflare</a> <a id="pagina" href="/page/patch.zip">pagina</a> <a id="desisto" href="/slowstart/desisto.zip">desisto</a>' +
                   '<form id="formpost" method="post" action="/files/formulario.zip"><input name="ano" value="2025 e 2026"><button id="postbtn">post</button></form>' +
                   '<form id="formmulti" method="post" enctype="multipart/form-data" action="/files/formmulti.zip"><input name="x" value="1"><button id="multibtn">multi</button></form>');
  }
  if (req.url === "/setcdn") { // the file server's own login cookie (a different site: localhost)
    res.writeHead(200, { "Content-Type": "text/html", "Set-Cookie": "cdn=1; Path=/" });
    return res.end("ok");
  }
  if (req.url.startsWith("/redir/")) { // the site's link leads to a signed address on another site
    redirSeen.push(req.headers.cookie || "");
    res.writeHead(302, { Location: `http://localhost:8771/cdnfiles/cdn.zip?token=${Date.now()}` });
    return res.end();
  }
  if (req.url.startsWith("/cdnfiles/")) {
    cdnSeen.push(req.headers.cookie || "");
    if (!(req.headers.cookie || "").includes("cdn=1")) { res.writeHead(403); return res.end("login cdn"); }
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = m && m[2] ? +m[2] : BIG.length - 1;
    const h = { "Content-Type": "application/zip", "Accept-Ranges": "bytes", "Content-Length": end - start + 1,
                "Content-Disposition": 'attachment; filename="cdn.zip"' };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    return sendPaced(res, BIG.subarray(start, end + 1));
  }
  if (req.url === "/media.html") { // a page that plays a video file and loads an HLS stream
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return res.end('<html><head><meta charset="utf-8"><title>Página com vídeo</title></head><body>' +
                   '<video src="/media/filme.mp4" preload="auto" muted autoplay></video>' +
                   '<script>fetch("/hls/lista.m3u8"); fetch("/hls/parte1.ts");</script></body></html>');
  }
  if (req.url.startsWith("/media/filme.mp4")) {
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = m && m[2] ? +m[2] : BIG.length - 1;
    const h = { "Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Content-Length": end - start + 1 };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    return sendPaced(res, BIG.subarray(start, end + 1));
  }
  if (req.url === "/hls/lista.m3u8") {
    res.writeHead(200, { "Content-Type": "application/vnd.apple.mpegurl" });
    return res.end("#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\nparte1.ts\n#EXT-X-ENDLIST\n");
  }
  if (req.url === "/hls/parte1.ts") {
    res.writeHead(200, { "Content-Type": "video/mp2t", "Content-Length": 300000 });
    return res.end(Buffer.alloc(300000));
  }
  if (req.url === "/video.html") {
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return res.end('<html><head><meta charset="utf-8"><title>Clip de teste</title></head>' +
                   '<body><video src="/clip.mp4" controls></video></body></html>');
  }
  if (req.url === "/clip.mp4" && clip) {
    res.writeHead(200, { "Content-Type": "video/mp4", "Content-Length": clip.length });
    return res.end(clip);
  }
  if (req.url.startsWith("/once/")) { // a link valid only once (signed for one request)
    onceSeen.push(req.headers["user-agent"] || "");
    const first = !onceUsed;
    onceUsed = true;
    if (!first && !(req.headers.range || "").startsWith("bytes=")) { res.writeHead(403); return res.end("link expirado"); }
    if (!first) { // the browser resuming its own download: same visitor, range continues
      const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
      if (!m || (req.headers["user-agent"] || "") !== browserUA) { res.writeHead(403); return res.end("link expirado"); }
    }
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = BIG.length - 1;
    if (!first && start === 0) { res.writeHead(403); return res.end("link expirado"); } // the app's check
    const h = { "Content-Type": "application/zip", "Accept-Ranges": "bytes", "Content-Length": end - start + 1,
                "Content-Disposition": 'attachment; filename="mod_umavez.zip"' };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    let i = start; // slow enough that the browser is still downloading when the app is asked
    const tick = () => {
      if (res.destroyed) return;
      if (i > end) return res.end();
      res.write(BIG.subarray(i, Math.min(i + 65536, end + 1))); i += 65536; setTimeout(tick, 20);
    };
    return tick();
  }
  if (req.url.startsWith("/slowstart/")) { // answers the app only after 6 s (the browser's stays paused)
    const first = !slowStartUsed;
    slowStartUsed = true;
    const send = () => {
      if (res.destroyed) return;
      const h = { "Content-Type": "application/zip", "Accept-Ranges": "bytes", "Content-Length": BIG.length,
                  "Content-Disposition": 'attachment; filename="desisto.zip"' };
      res.writeHead(200, h);
      let i = 0;
      const tick = () => {
        if (res.destroyed) return;
        if (i >= BIG.length) return res.end();
        res.write(BIG.subarray(i, i + 65536)); i += 65536; setTimeout(tick, 40);
      };
      tick();
    };
    return first ? send() : setTimeout(send, 6000);
  }
  if (req.url.startsWith("/page/")) { // the file for the browser, a page ("wait 5 s...") for anyone else
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = BIG.length - 1;
    const first = !pageUsed;
    pageUsed = true;
    if (!first && start === 0) {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      return res.end("<html><body>O download começa em 5 segundos...</body></html>");
    }
    const h = { "Content-Type": "application/zip", "Accept-Ranges": "bytes", "Content-Length": end - start + 1,
                "Content-Disposition": 'attachment; filename="patch.zip"' };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    let i = start;
    const tick = () => {
      if (res.destroyed) return;
      if (i > end) return res.end();
      res.write(BIG.subarray(i, Math.min(i + 65536, end + 1))); i += 65536; setTimeout(tick, 20);
    };
    return tick();
  }
  if (req.url.startsWith("/ua/")) { // like Cloudflare: only the same browser identity gets the file
    uaSeen.push(req.headers["user-agent"] || "");
    if ((req.headers["user-agent"] || "") !== browserUA || (req.headers["sec-ch-ua"] || "") !== browserCH) {
      res.writeHead(403); return res.end("verificação");
    }
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = m && m[2] ? +m[2] : BIG.length - 1;
    const h = { "Content-Type": "application/zip", "Accept-Ranges": "bytes", "Content-Length": end - start + 1,
                "Content-Disposition": 'attachment; filename="protegido.zip"' };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    return sendPaced(res, BIG.subarray(start, end + 1));
  }
  if (req.url.startsWith("/get?")) { // a link without the file name: only the server says it is a .zip
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = m && m[2] ? +m[2] : BIG.length - 1;
    const h = { "Content-Type": "application/x-zip-compressed", "Accept-Ranges": "bytes", "Content-Length": end - start + 1,
                "Content-Disposition": 'attachment; filename="pacote.zip"' };
    if (m) h["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, h);
    return sendPaced(res, BIG.subarray(start, end + 1));
  }
  const slow = req.url.startsWith("/slow/");
  if (req.url.startsWith("/files/") || slow) {
    cookiesSeen.push(req.headers.cookie || "");
    appMethods.push(req.method + " " + req.url);
    if (!(req.headers.cookie || "").includes("sessao=abc123")) { res.writeHead(403); return res.end("login"); }
    const name = req.url.split("/").pop();
    const m = /bytes=(\d+)-(\d*)/.exec(req.headers.range || "");
    const start = m ? +m[1] : 0, end = m && m[2] ? +m[2] : BIG.length - 1;
    const headers = { "Content-Type": "application/zip", "Accept-Ranges": "bytes",
                      "Content-Disposition": `attachment; filename="${name}"`, "Content-Length": end - start + 1 };
    if (m) headers["Content-Range"] = `bytes ${start}-${end}/${BIG.length}`;
    res.writeHead(m ? 206 : 200, headers);
    const body = BIG.subarray(start, end + 1);
    if (!slow) return sendPaced(res, body);
    let i = 0; // ~400 KB/s in total, so we can watch / pause / cancel it
    const tick = () => {
      if (res.destroyed) return;
      if (i >= body.length) return res.end();
      res.write(body.subarray(i, i + 16384)); i += 16384; setTimeout(tick, 40);
    };
    return tick();
  }
  res.writeHead(404); res.end();
});

// ------------------------------------------------------------------ helpers
let app = null;
function ping() {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port: 17890, path: "/ping", headers: { "X-FlowDL": "1" },
                           timeout: 500 }, (r) => { r.resume(); resolve(r.statusCode === 200); });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}
async function waitFor(fn, ms = 15000, step = 250) {
  const end = Date.now() + ms;
  while (Date.now() < end) { if (await fn()) return true; await sleep(step); }
  return false;
}
async function startApp(settings) {
  fs.mkdirSync(path.join(CFG, "FlowDownloads"), { recursive: true });
  fs.writeFileSync(path.join(CFG, "FlowDownloads", "settings.json"),
                   JSON.stringify({ dest_dir: DL, background_hint_shown: true, ...settings }));
  app = spawn(APP_PY, [path.join(ROOT, "Flow Downloads.pyw"), "--background"],
              { env: { ...process.env, XDG_CONFIG_HOME: CFG, APPDATA: CFG }, stdio: "inherit" });
  return waitFor(ping, 10000);
}
async function stopApp() {
  if (app) { app.kill(); app = null; }
  spawnSync("pkill", ["-f", "flowdl.service import run"]);
  spawnSync("pkill", ["-f", "Flow Downloads.pyw"]); // also one the browser started
  await waitFor(async () => !(await ping()), 5000);
}
function appTasks() {
  try { return JSON.parse(fs.readFileSync(path.join(CFG, "FlowDownloads", "downloads.json"))).tasks; }
  catch { return []; }
}
function windows(name) {
  const r = spawnSync("xdotool", ["search", "--onlyvisible", "--name", name], { encoding: "utf8" });
  return r.stdout.trim().split("\n").filter(Boolean);
}
async function pressIn(name, key) {
  if (!(await waitFor(() => windows(name).length > 0, 15000))) return false;
  spawnSync("xdotool", ["windowfocus", "--sync", windows(name)[0]]);
  spawnSync("xdotool", ["key", key]);
  return true;
}
const leftovers = () => (fs.existsSync(DL) ? fs.readdirSync(DL).filter((f) => f.endsWith(".part") || f.endsWith(".json")) : []);
const sameAsBig = (file) => fs.existsSync(file) && fs.readFileSync(file).equals(BIG);

(async () => {
  await new Promise((r) => site.listen(8771, "127.0.0.1", r));
  const SITE = "http://127.0.0.1:8771";
  check("Flow Downloads arranca em segundo plano", await startApp({}));

  const keyHost = registerKeyHost(WORK, CFG, APP_PY);
  const ctx = await chromium.launchPersistentContext(path.join(WORK, "profile"), {
    headless: false, acceptDownloads: true, downloadsPath: BROWSER_DL,
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`],
  });
  let [sw] = ctx.serviceWorkers();
  if (!sw) sw = await ctx.waitForEvent("serviceworker");
  const extId = new URL(sw.url()).host;
  const page = await ctx.newPage();
  await page.goto(SITE + "/");
  const all = () => sw.evaluate(() => new Promise((r) => chrome.downloads.search({}, r)));
  const mirrored = async (name) => (await all()).find((d) => d.url.startsWith("http://127.0.0.1:17890/stream/") &&
                                                          d.filename.includes(name) || (d.url.startsWith("http://127.0.0.1:17890/stream/") && d.id === mirrored.ids?.[name]));
  const byUrl = async () => (await all()).filter((d) => d.url.startsWith("http://127.0.0.1:17890/stream/"));
  const popup = async () => {
    const p = await ctx.newPage();
    await p.goto(`chrome-extension://${extId}/popup.html`);
    await p.waitForFunction(() => document.getElementById("appState").textContent !== "verificando...");
    return p;
  };
  const newest = async (before) => {
    let item = null;
    await waitFor(async () => { const l = await byUrl(); item = l.find((d) => !before.includes(d.id)); return !!item; }, 15000);
    return item;
  };
  const finished = async (id, ms = 30000) => {
    let it = null;
    await waitFor(async () => { [it] = await sw.evaluate((i) => new Promise((r) => chrome.downloads.search({ id: i }, r)), id); return it && it.state === "complete"; }, ms);
    return it;
  };

  // 1. Click a download link: the app downloads it, and the browser shows it in its list.
  let ids = (await byUrl()).map((d) => d.id);
  await page.click("#relatorio");
  let item = await newest(ids);
  check("O download aparece na lista do navegador", !!item, item ? item.filename : "");
  item = item && await finished(item.id);
  check("No navegador fica 'concluído', com o ficheiro inteiro", !!item && item.state === "complete" && sameAsBig(item.filename),
        item ? `${item.state} ${item.error || ""} ${item.bytesReceived}/${item.totalBytes} igual=${sameAsBig(item.filename)}` : "nenhum");
  check("O download original do site foi substituído pelo da app", (await all()).every((d) => d.url.startsWith(APP)));
  check("Cookie de login enviado ao site", cookiesSeen.every((c) => c.includes("sessao=abc123")), `${cookiesSeen.length} pedidos`);
  await waitFor(() => leftovers().length === 0, 5000);
  check("A app não deixa cópia temporária (o ficheiro fica só na pasta do navegador)", leftovers().length === 0, leftovers().join(","));
  // (Playwright saves the browser's downloads under a GUID without extension; the app only
  // takes a path of the same kind of file, so there it must keep its own instead.)
  const guidName = !!item && !path.extname(item.filename);
  const pointsTo = (t) => guidName ? t.path === path.join(DL, "relatorio.zip") : t.path === (item && item.filename);
  await waitFor(() => appTasks().some(pointsTo), 5000);
  check("Na lista da app, o download aponta para o ficheiro do navegador" + (guidName ? " (nome GUID: recusado)" : ""),
        appTasks().some(pointsTo), item ? item.filename : "");

  let pp = await popup();
  let last = await pp.textContent("#last");
  check("O popup diz o que aconteceu ao último download", /relatorio\.zip.*(baixado pela app|enviado à app)/.test(last), last);
  await pp.close();

  // 1b. The same link again: the app asks (open the existing file / download again / cancel).
  const before1b = (await all()).length;
  await page.click("#relatorio");
  check("Mesmo link outra vez: a app pergunta (download repetido)", await pressIn("^Download repetido$", "Escape"));
  await sleep(2000);
  check("…e ao cancelar nada novo aparece", (await all()).length === before1b &&
        appTasks().filter((t) => (t.url || "").endsWith("/relatorio.zip")).length === 1);

  // 2. A slower download: progress window, pause / resume from the browser's list.
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#lento");
  item = await newest(ids);
  if (false) { console.log("DEBUG all:", JSON.stringify((await all()).map(d=>[d.url.slice(0,60), d.state, d.error])), "tasks:", JSON.stringify(appTasks().map(t=>[t.filename,t.status,t.mirror])), "wins:", spawnSync("xdotool",["search","--onlyvisible","--name","."],{encoding:"utf8"}).stdout.split("\n").filter(Boolean).map(w=>spawnSync("xdotool",["getwindowname",w],{encoding:"utf8"}).stdout.trim())); }
  check("Abre a janela de progresso da app", await waitFor(() => windows("lento.zip").length > 0, 8000));
  await waitFor(async () => { const [i] = await sw.evaluate((x) => new Promise((r) => chrome.downloads.search({ id: x }, r)), item.id); return i.bytesReceived > 300000; }, 15000);
  const [during] = await sw.evaluate((x) => new Promise((r) => chrome.downloads.search({ id: x }, r)), item.id);
  check("O navegador mostra o progresso a avançar", during.state === "in_progress" && during.bytesReceived > 0 && during.totalBytes === BIG.length,
        `${during.bytesReceived}/${during.totalBytes}`);
  await sw.evaluate((x) => chrome.downloads.pause(x), item.id);
  check("Pausar no navegador pausa a app", await waitFor(() => appTasks().some((t) => t.filename === "lento.zip" && t.status === "Pausado"), 8000));
  await sleep(1000);
  await sw.evaluate((x) => chrome.downloads.resume(x), item.id);
  item = await finished(item.id, 40000);
  check("Retomar no navegador continua e termina, ficheiro inteiro", !!item && sameAsBig(item.filename));
  check("A janela de progresso fecha-se sozinha no fim", await waitFor(() => windows("lento.zip").length === 0, 5000));

  // 3. Cancel in the browser: the app cancels too and removes its temporary file.
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#cancelar");
  item = await newest(ids);
  await sleep(1500);
  await sw.evaluate((x) => chrome.downloads.cancel(x), item.id);
  check("Cancelar no navegador cancela na app", await waitFor(() => !appTasks().some((t) => t.filename === "cancelar.zip"), 8000));
  check("…e apaga a cópia temporária", await waitFor(() => leftovers().length === 0, 5000), leftovers().join(","));
  await waitFor(() => windows("cancelar.zip").length === 0, 5000);

  // 3b. A form (POST) download: the app sends the same form (fields, type, origin) and
  // downloads the file; a multipart form (it may carry files) stays with the browser.
  const beforeForm = (await byUrl()).map((d) => d.id);
  await page.click("#postbtn");
  // (the app's copy goes to the browser's list, as for links: the browser gets it from the app)
  let formItem = await newest(beforeForm);
  formItem = formItem && await finished(formItem.id);
  check("Download de formulário (POST) baixado pela app e entregue inteiro ao navegador",
        !!formItem && formItem.state === "complete" && sameAsBig(formItem.filename),
        (formItem ? formItem.filename : "") + " | " + appMethods.filter((m) => m.includes("formulario")).join(", "));
  const forms = postBodies.filter((b) => b.startsWith("/files/formulario.zip "));
  check("…com o mesmo formulário que o navegador enviou",
        forms.length === 2 && forms[0] === forms[1] && forms[1].includes("ano=2025+e+2026") &&
        forms[1].includes("application/x-www-form-urlencoded") && forms[1].includes(SITE), forms.join(" || "));
  check("…e o formulário não fica guardado em texto na lista", !fs.readFileSync(path.join(CFG, "FlowDownloads", "downloads.json"), "utf8").includes("ano="));
  await page.goto(SITE + "/");
  const n2 = (await all()).length;
  await page.click("#multibtn");
  await waitFor(async () => (await all()).length > n2, 10000);
  await waitFor(async () => { const l = await all(); const p2 = l.find((d) => d.url.endsWith("/formmulti.zip")); return p2 && p2.state === "complete"; }, 10000);
  const multi = (await all()).find((d) => d.url.endsWith("/formmulti.zip"));
  check("Formulário com ficheiros (multipart) fica com o navegador", !!multi && multi.state === "complete" &&
        !appTasks().some((t) => (t.filename || "").includes("formmulti")),
        appMethods.filter((m) => m.includes("formmulti")).join(", "));
  await page.goto(SITE + "/");

  // 3b'. A type not in the app's list (.txt): the browser keeps it, without re-downloading.
  const n3 = (await all()).length;
  await page.click("#notas");
  await waitFor(async () => { const t = (await all()).find((d) => d.url.endsWith("/notas.txt")); return t && t.state === "complete"; }, 10000);
  const notas = (await all()).find((d) => d.url.endsWith("/notas.txt"));
  check("Tipo fora da lista (.txt) fica com o navegador", !!notas && notas.state === "complete" &&
        (await all()).length === n3 + 1 && !appTasks().some((t) => (t.filename || "").includes("notas")),
        appMethods.filter((m) => m.includes("notas")).length + " pedido(s) ao site");

  pp = await popup();
  last = await pp.textContent("#last");
  check("…e porque é que um download ficou com o navegador", /notas\.txt.*tipo fora da lista/.test(last), last);
  await pp.close();

  // 3b''. A link whose address has no file name (/get?id=7): only the server says "pacote.zip".
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#semnome");
  let pacote = await newest(ids);
  pacote = pacote && await finished(pacote.id);
  check("Link sem nome no endereço (o servidor diz que é .zip): a app apanha", !!pacote && sameAsBig(pacote.filename) &&
        appTasks().some((t) => (t.url || "").endsWith("/get?id=7")), pacote ? pacote.filename : "não apanhou");
  await page.goto(SITE + "/");

  // 3e. Old-style accents in the address (Latin-1 %E7 = "c cedilla"), common on Brazilian sites.
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#acento");
  let acento = await newest(ids);
  acento = acento && await finished(acento.id);
  check("Link com acentos à antiga (%E7): a app apanha", !!acento && sameAsBig(acento.filename) &&
        appTasks().some((t) => (t.url || "").includes("Atualiza%E7%E3o")), acento ? acento.filename : "não apanhou");
  await page.goto(SITE + "/");

  // 3f. A link valid only once: the app is refused, so the browser keeps (and finishes) its own.
  let n3f = (await all()).length;
  await page.click("#umavez");
  let umavez = null;
  await waitFor(async () => { umavez = (await all()).find((d) => d.url.includes("/once/")); return umavez && umavez.state === "complete"; }, 30000);
  pp = await popup();
  last = await pp.textContent("#last");
  await pp.close();
  await waitFor(() => !appTasks().some((t) => (t.url || "").includes("/once/")), 10000); // the app tidies up
  check("Link que só serve uma vez: o Brave termina o seu próprio download, intacto",
        !!umavez && umavez.state === "complete" && sameAsBig(umavez.filename) &&
        !appTasks().some((t) => (t.url || "").includes("/once/")),
        umavez ? `${umavez.state} ${umavez.error || ""} ${umavez.bytesReceived}/${umavez.totalBytes}` : "nenhum");
  check("…e o popup explica porquê", /mod_umavez\.zip.*Brave baixou sozinho/.test(last), last);
  await page.goto(SITE + "/");

  // 3g. Like Cloudflare: the site only serves the same browser identity (User-Agent).
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#cloudflare");
  let prot = await newest(ids);
  prot = prot && await finished(prot.id);
  check("Site que exige a identidade do navegador (tipo Cloudflare): a app consegue",
        !!prot && sameAsBig(prot.filename) && appTasks().some((t) => (t.url || "").includes("/ua/")),
        `${prot ? prot.filename : "não"} pedidos=${uaSeen.length} sec-ch-ua=${browserCH ? "sim" : "não"}`);
  await page.goto(SITE + "/");

  // 3h. The site answers the app with a page ("your download starts in 5 s") instead of the file:
  // the app must not save that page; the browser keeps its own download.
  await page.click("#pagina");
  let pag = null;
  await waitFor(async () => { pag = (await all()).find((d) => d.url.includes("/page/")); return pag && pag.state === "complete"; }, 30000);
  pp = await popup();
  last = await pp.textContent("#last");
  await pp.close();
  const pageLeft = () => (fs.existsSync(DL) ? fs.readdirSync(DL, { recursive: true }).filter((f) => String(f).includes("patch")) : []);
  await waitFor(() => !appTasks().some((t) => (t.url || "").includes("/page/")) && pageLeft().length === 0, 10000);
  check("Site que dá à app uma página em vez do ficheiro: o Brave termina o seu, intacto",
        !!pag && pag.state === "complete" && sameAsBig(pag.filename) &&
        !appTasks().some((t) => (t.url || "").includes("/page/")) &&
        !(fs.existsSync(DL) && fs.readdirSync(DL, { recursive: true }).some((f) => String(f).includes("patch"))),
        `${pag ? pag.state : "nenhum"} | ${last} | app=${appTasks().filter((t) => (t.url || "").includes("/page/")).map((t) => t.status).join(",")} | ficheiros=${fs.existsSync(DL) ? fs.readdirSync(DL, { recursive: true }).filter((f) => String(f).includes("patch")).join(",") : ""}`);
  await page.goto(SITE + "/");

  // 3i. Cancelled in the browser while the app is still checking: it must not come back.
  await page.click("#desisto");
  let orig = null;
  await waitFor(async () => { orig = (await all()).find((d) => d.url.includes("/slowstart/")); return orig && orig.paused; }, 10000);
  const pausedSeen = !!orig && orig.paused;
  if (orig) await sw.evaluate((i) => new Promise((r) => chrome.downloads.cancel(i, r)), orig.id);
  await sleep(9000); // longer than the app's 6 s wait for the site
  const desisto = (await all()).filter((d) => d.url.includes("/slowstart/") || (d.filename || "").includes("desisto"));
  check("Cancelado no navegador enquanto a app verificava: não volta a aparecer",
        pausedSeen && desisto.every((d) => d.state !== "complete" && d.state !== "in_progress") &&
        !appTasks().some((t) => (t.url || "").includes("/slowstart/")),
        `pausado=${pausedSeen} ${desisto.map((d) => d.state).join(",")} app=${appTasks().filter((t) => (t.url || "").includes("/slowstart/")).length}`);
  await page.goto(SITE + "/");

  // 3j. Alt+click: the browser keeps this one.
  const keptByBrowser = async (name) => {
    let d = null;
    await waitFor(async () => { d = (await all()).find((x) => x.url.endsWith("/" + name)); return d && d.state === "complete"; }, 15000);
    return !!d && d.state === "complete" && sameAsBig(d.filename) && !appTasks().some((t) => (t.url || "").endsWith("/" + name));
  };
  const lastLine = async () => { const q = await popup(); const t = await q.textContent("#last"); await q.close(); return t; };
  await page.click("#altclique", { modifiers: ["Alt"] });
  check("Alt+clique: o navegador baixa sozinho", await keptByBrowser("altclique.zip"));
  check("…e o popup diz porquê", /altclique\.zip.*Alt\+clique/.test(await lastLine()));

  // 3k. The popup's "next download stays in the browser".
  pp = await popup();
  await pp.click("#next");
  await pp.close();
  await page.click("#proximo");
  check("Botão \"Próximo download fica no navegador\"", await keptByBrowser("proximo.zip"));
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#relatorio2");
  check("…e só vale para um download (o seguinte volta à app)", !!(await newest(ids)));
  await page.goto(SITE + "/");

  // 3l. "Capture on this site" off: this site's downloads stay with the browser; on again: back to the app.
  pp = await popup();
  const off = await pp.evaluate(() => new Promise((r) => chrome.runtime.sendMessage({ type: "site", host: "127.0.0.1", skip: true }, r)));
  await pp.close();
  await page.click("#ignorado");
  check("Site desligado no menu: fica com o navegador", off.skipped === true && await keptByBrowser("ignorado.zip"));
  check("…com o motivo no popup", /ignorado\.zip.*site ignorado/.test(await lastLine()));
  pp = await popup();
  const on = await pp.evaluate(() => new Promise((r) => chrome.runtime.sendMessage({ type: "site", host: "127.0.0.1", skip: false }, r)));
  await pp.close();
  check("…e volta a ser capturado quando se liga de novo", on.skipped === false);
  await page.goto(SITE + "/");

  // 3c. A link that redirects to a signed address on another site with its own login cookie.
  const cdnPage = await ctx.newPage();
  await cdnPage.goto("http://localhost:8771/setcdn");
  await cdnPage.close();
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#cdn");
  item = await newest(ids);
  item = item && await finished(item.id);
  check("Link que redireciona para outro site: termina, ficheiro inteiro", !!item && sameAsBig(item.filename));
  check("Cada site recebeu só os seus cookies", redirSeen.length > 0 && redirSeen.every((c) => c.includes("sessao=abc123")) &&
        cdnSeen.length > 0 && cdnSeen.every((c) => c.includes("cdn=1") && !c.includes("sessao")),
        `link: ${redirSeen.length} pedidos, servidor de ficheiros: ${cdnSeen.length} pedidos`);
  const cdnTask = appTasks().find((t) => t.url.includes("/redir/cdn.zip"));
  check("A app guardou o link original e o endereço final", !!cdnTask && (cdnTask.final_url || "").includes("/cdnfiles/"),
        cdnTask ? `${cdnTask.url} → ${cdnTask.final_url}` : "não encontrado");

  // 4. Right-click menu "Baixar com Flow Downloads" (same code the menu calls).
  ids = (await byUrl()).map((d) => d.id);
  await sw.evaluate((u) => sendToApp(u, "", "http://127.0.0.1:8771/"), SITE + "/files/menu.zip");
  item = await newest(ids);
  const menuFound = !!item;
  item = item && await finished(item.id);
  check("Menu do botão direito: também aparece e termina no navegador", !!item && sameAsBig(item.filename),
        menuFound ? `${item && item.state} ${item && item.error}` : "não apareceu");

  // 5. Popup: video link -> quality window -> download (app only).
  let p = await popup();
  check("Menu da extensão mostra a app aberta", (await p.textContent("#appState")) === "aberto");
  if (clip) {
    await p.fill("#url", SITE + "/video.html");
    await p.click("#go");
    await p.waitForFunction(() => /Enviado|consegui/.test(document.getElementById("msg").textContent));
    check("Baixar vídeo: link enviado", /Enviado/.test(await p.textContent("#msg")));
    check("Janela de qualidade do vídeo abriu", await waitFor(() => windows("^Baixar v").length > 0, 15000));
    await sleep(4000);
    await pressIn("^Baixar v", "Return");
    const videoDir = path.join(DL, "Vídeos"); // category folder
    check("Vídeo descarregado (na pasta Vídeos)", await waitFor(() => fs.existsSync(videoDir) &&
      fs.readdirSync(videoDir).some((f) => f.endsWith(".mp4") && fs.statSync(path.join(videoDir, f)).size > 10000), 40000));
  }

  // 5b. "Nesta página": the popup lists the video file and the stream this page loaded (not the
  // stream's pieces); "Baixar" on the file downloads it with the app.
  await page.goto(SITE + "/media.html");
  const [mtab] = await sw.evaluate((u) => new Promise((r) => chrome.tabs.query({ url: u }, r)), SITE + "/media.html");
  let found = [];
  await waitFor(async () => {
    found = (await p.evaluate((id) => new Promise((r) => chrome.runtime.sendMessage({ type: "pageMedia", tabId: id }, r)),
                              mtab.id)).media || [];
    return found.some((m) => m.url.includes("filme.mp4")) && found.some((m) => m.kind === "hls");
  }, 15000);
  const filme = found.find((m) => m.url.includes("filme.mp4"));
  check("Nesta página: lista o vídeo e a transmissão, sem os pedaços", !!filme && filme.kind === "video" &&
        filme.size === BIG.length && found.some((m) => m.kind === "hls" && m.url.endsWith("lista.m3u8")) &&
        !found.some((m) => m.url.includes("parte1.ts")), found.map((m) => `${m.kind}:${m.url.split("/").pop()}:${m.size}`).join(" "));
  if (filme) {
    const ok = await p.evaluate(([m, page]) => new Promise((r) => chrome.runtime.sendMessage(
      { type: "getMedia", media: m, page, title: "Página com vídeo" }, r)), [filme, SITE + "/media.html"]);
    const videoDir = path.join(DL, "Vídeos");
    check("…e \"Baixar\" num ficheiro baixa-o com a app", ok.ok && await waitFor(() =>
      appTasks().some((t) => (t.url || "").endsWith("/media/filme.mp4") && t.status === "Concluído") &&
      fs.existsSync(videoDir) && fs.readdirSync(videoDir).some((f) => f.startsWith("filme") && sameAsBig(path.join(videoDir, f))), 30000));
    const hls = found.find((m) => m.kind === "hls");
    await p.evaluate(([m, page]) => new Promise((r) => chrome.runtime.sendMessage(
      { type: "getMedia", media: m, page, title: "Página com vídeo" }, r)), [hls, SITE + "/media.html"]);
    check("…e numa transmissão abre a janela de qualidade da app", await waitFor(() => windows("^Baixar v").length > 0, 15000));
    await pressIn("^Baixar v", "Escape");
  }
  await page.goto(SITE + "/");
  const after5b = (await p.evaluate((id) => new Promise((r) => chrome.runtime.sendMessage({ type: "pageMedia", tabId: id }, r)),
                                    mtab.id)).media || [];
  check("…e a lista recomeça quando se muda de página", after5b.length === 0, String(after5b.length));

  // 6. "Abrir Flow Downloads" and Ctrl+W.
  await p.click("#open");
  check("Botão 'Abrir Flow Downloads' mostra a janela", await waitFor(() => windows("^Flow Downloads$").length > 0));
  await pressIn("^Flow Downloads$", "ctrl+w");
  check("Ctrl+W fecha a janela e a app continua", await waitFor(async () =>
    windows("^Flow Downloads$").length === 0 && await ping(), 20000)); // it may be restarting light
  await p.close().catch(() => {});

  // 7. Capture switched off: the browser downloads by itself.
  p = await popup();
  await p.uncheck("#capture");
  await p.close();
  const n0 = (await all()).length;
  await page.click("#off");
  await sleep(3000);
  const offItem = (await all()).find((d) => d.url.endsWith("/off.zip"));
  check("Captura desligada: o navegador descarrega sozinho", (await all()).length === n0 + 1 && !!offItem &&
        offItem.state === "complete" && windows("off.zip").length === 0);
  check("Ícone mostra OFF", (await sw.evaluate(() => chrome.action.getBadgeText({}))) === "OFF");
  p = await popup();
  await p.check("#capture");
  await p.close();

  // 8. With confirmation turned on: "Baixar agora" -> shown in the browser; Esc -> nothing.
  await stopApp();
  await startApp({ confirm_browser: true });
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#confirmado");
  check("Com confirmação: abre a janela de confirmação", await pressIn("^Download do navegador$", "Return"));
  item = await newest(ids);
  item = item && await finished(item.id);
  check("…e depois de confirmar aparece e termina no navegador", !!item && sameAsBig(item.filename));
  const n1 = (await all()).length;
  await page.click("#naoquero");
  await pressIn("^Download do navegador$", "Escape");
  await sleep(2500);
  check("Cancelar na confirmação: nada fica no navegador", (await all()).length === n1);

  // 9. App closed (and not installed: nothing to start it): the browser handles the download.
  await stopApp();
  fs.unlinkSync(keyHost.manifest);
  const before = (await all()).length;
  await page.click("#fechado");
  await sleep(3000);
  const after = await all();
  const closedItem = after.find((d) => d.url.endsWith("/fechado.zip"));
  check("App fechada: o navegador descarrega normalmente", after.length === before + 1 && !!closedItem &&
        closedItem.state === "complete");
  p = await popup();
  check("Menu da extensão mostra a app fechada", (await p.textContent("#appState")) === "fechado");
  await p.close();

  // 10. Installed app registered with the browser (as the app does on Windows): the browser
  // starts it when it is closed, and the download is still taken by the app.
  const hostDir = path.join(WORK, "profile", "NativeMessagingHosts");
  fs.mkdirSync(hostDir, { recursive: true });
  const hostScript = keyHost.script; // (the same program now also starts the app)
  fs.writeFileSync(hostScript, `#!/bin/sh\nexport XDG_CONFIG_HOME="${CFG}" APPDATA="${CFG}"\n` +
                               `exec "${APP_PY}" "${path.join(ROOT, "Flow Downloads.pyw")}" "$@"\n`, { mode: 0o755 });
  fs.writeFileSync(path.join(hostDir, "com.flowdownloads.app.json"), JSON.stringify({
    name: "com.flowdownloads.app", description: "Flow Downloads", path: hostScript, type: "stdio",
    allowed_origins: [`chrome-extension://${extId}/`] }));
  fs.writeFileSync(path.join(CFG, "FlowDownloads", "settings.json"),  // normal settings again (no confirmation)
                   JSON.stringify({ dest_dir: DL, background_hint_shown: true }));
  check("A extensão tem o ID fixo que a app autoriza", extId === "iomfaojagjphjdphkipgejgebijmpfph", extId);
  ids = (await byUrl()).map((d) => d.id);
  await page.click("#abreapp");
  let viaApp = await newest(ids);
  viaApp = viaApp && await finished(viaApp.id);
  const lastNm = await (async () => { const q = await popup(); const t = await q.textContent("#last"); await q.close(); return t; })();
  check("App fechada: o navegador abre-a sozinho e ela apanha o download", await ping() && !!viaApp &&
        sameAsBig(viaApp.filename) && appTasks().some((t) => (t.url || "").endsWith("/abreapp.zip")),
        `${viaApp ? viaApp.filename : "não"} | ${lastNm}`);
  await stopApp();
  p = await popup();
  await p.click("#open");
  check("Botão \"Abrir Flow Downloads\" abre a app fechada", await waitFor(ping, 20000));
  await stopApp();

  await ctx.close();
  site.close();
  const failed = results.filter((r) => !r).length;
  console.log(`\n${results.length - failed}/${results.length} verificações passaram`);
  process.exit(failed ? 1 : 0);
})().catch(async (e) => {
  console.error("ERRO", e);
  await stopApp();
  process.exit(1);
});
