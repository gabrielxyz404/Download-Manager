<p align="center"><img src="assets/logo.png" width="160" alt="Flow Downloads"></p>

<h1 align="center">Flow Downloads</h1>

<p align="center"><a href="README.md">Português</a> · <b>English</b></p>

<p align="center">A free, fast and lightweight download manager for Windows.<br>
Multiple connections per file, resume, videos, torrents and integration with Brave, Chrome and Edge.</p>

<p align="center"><a href="https://github.com/zivolabs/Flow-Downloads/releases/latest/download/FlowDownloads-Setup.exe"><b>⬇ Download the installer (Windows 10/11)</b></a></p>

<p align="center"><img src="assets/screenshot.png" width="800" alt="The Flow Downloads window"></p>

> **The app's interface is in Portuguese.** Menu names below are given in Portuguese (as you will see them
> in the app), with the English meaning in brackets.

## Install

1. Download [`FlowDownloads-Setup.exe`](https://github.com/zivolabs/Flow-Downloads/releases/latest/download/FlowDownloads-Setup.exe)
   and open it. No administrator rights needed.
2. **If Windows shows "Windows protected your PC"**: click **More info → Run anyway**.
   The warning appears because the installer does not have a paid digital signature yet, not because anything is wrong with it.
   To verify the file, its SHA-256 is in `SHA256SUMS.txt` on the
   [Releases](https://github.com/zivolabs/Flow-Downloads/releases/latest) page.
3. Install the [browser extension](#browser-extension) so that browser downloads go to the app.

The app updates itself: it looks for new versions once a day (or via **⚙ → Ajuda → Procurar atualizações**
[Help → Check for updates]) and only installs an installer that matches the published SHA-256.

Problems or ideas: **⚙ → Ajuda → Reportar um problema** [Help → Report a problem], or [Issues](https://github.com/zivolabs/Flow-Downloads/issues)
(English is welcome).

## Light in the background

Flow Downloads is built to stay out of your computer's way:

| Situation | RAM | CPU |
|---|---|---|
| In the background, waiting for the browser | ~13 MB | 0% (never wakes up) |
| Downloading in the background (8 connections) | ~22 MB | < 1% |
| Window open | ~38 MB | almost 0% when idle |
| After closing the window | back to ~13 MB | 0% |

How:
- In the background **nothing polls**: the program sleeps until the browser sends a download.
- The window only exists while it is being used. When you close it (X or **Ctrl+W**), Flow Downloads keeps
  running in the background and gives the window's memory back to the system. To quit for good: **⚙ → Sair** [Quit] (**Ctrl+Q**).
- When the browser sends a download, **only the small confirmation window** appears, not the whole program.
- The download engine and video support are only loaded when needed.
- Opening Flow Downloads again (or clicking **Abrir Flow Downloads** [Open Flow Downloads] in the extension) shows the window that is already running.
- **⚙ → Configurações → Sistema → Iniciar com o computador** [Settings → System → Start with the computer] keeps it ready in the background whenever you turn on the PC.

## Features

| Feature | Flow Downloads |
|---|---|
| Download acceleration (multiple connections) | ✅ up to 32 connections per file, with a server speed test |
| Dynamic segmentation | ✅ when a connection finishes, it splits the largest remaining piece in half |
| Resume | ✅ pause/resume and carry on where it stopped; reconnects by itself if the internet drops; downloads that were running start again when Flow Downloads reopens (after closing it, restarting the PC or a power cut) |
| Video and audio capture | ✅ paste the link into the Flow Downloads button in the browser toolbar and pick the resolution (1080p, 720p...) or audio only as MP3 — no buttons covering the videos |
| Browser integration | ✅ extension for Chromium browsers (Brave, Chrome, Edge, Opera); also right-click → "Baixar com Flow Downloads" [Download with Flow Downloads] |
| One-click download | ✅ click a download link in the browser and Flow Downloads takes over |
| Download also shown in the browser | ✅ the transfer appears in the browser's download list (with progress), a small app progress window opens, and at the end the browser shows the finished download, just as without the app |
| Speed limiter | ✅ overall and per download |
| Scheduler | ✅ start/stop at set times and days; when finished, close the app or shut down the PC |
| Site grabber | ✅ lists videos, music, documents etc. from a page (and from pages it links to) |
| Categories | ✅ Archives, Documents, Music, Programs, Videos, Pictures — each with its own folder and rules by type, address or name (**⚙ → Configurações → Downloads**) |
| File types taken from the browser | ✅ only the chosen types (or all), and sites to ignore (**⚙ → Configurações → Navegador** [Browser]) |
| Duplicate download | ✅ when adding a link that is already in the list: open / resume the existing one, or download again |
| Light / dark | ✅ black and white; the ◐ button switches in one click; **Automático** [Automatic] follows Windows |
| Customisable interface | ✅ details panel with the **part map**, filters in the sidebar or as buttons, columns of your choice (**⚙ → Colunas** [Columns]) |
| Download queue | ✅ configurable number of simultaneous downloads |
| Copied links | ✅ when you return to the app window, a copied link appears in the URL bar |
| HTTP / HTTPS / FTP | ✅ HTTP and HTTPS with multiple connections; FTP and FTPS too (with resume) |
| Torrents | ✅ magnet links and `.torrent` files: choose which files to download, pause and resume (**⚙ → Abrir ficheiro .torrent** [Open .torrent file], or paste the magnet into the bar) |
| Multiple selection | ✅ Ctrl+click, Shift+click, **Ctrl+A**, or drag with the **right mouse button** over the rows (like File Explorer); then Pause, Resume or Delete them all |
| Search the list | ✅ **Ctrl+F**: filters by name or site |
| Shortcuts | ✅ **Space** pauses/resumes, **Enter** opens, **F2** renames, **Delete** deletes, **Ctrl+Shift+Delete** removes finished downloads |
| Drag onto the window | ✅ links from the browser, `.torrent` files, `.url` shortcuts and `.txt` lists (Windows) |
| Export / import links | ✅ **⚙ → Downloads → Exportar links** [Export links] (a `.txt`) and **Importar links** [Import links] |
| Internet dropped | ✅ the download waits for the connection; if it still fails, it **resumes by itself when the internet comes back** |
| Taskbar | ✅ progress on the app's Windows taskbar button (red if a download fails) |
| Speed graph | ✅ in the right-hand panel, the last 2 minutes of the selected download |
| Alt+click | ✅ hold **Alt** while clicking a link to leave that download to the browser; in the extension menu: "capture on this site" and "next download stays in the browser" |
| Open the app from the browser | ✅ if Flow Downloads is closed, the browser starts it by itself on the next download |
| Checksum | ✅ "Checksum" field when adding (MD5/SHA-1/SHA-256/SHA-512) and "Verificar checksum..." [Verify checksum] in the right-click menu |
| When a download finishes | ✅ scan with Windows antivirus, extract `.zip`, run a command, open the file (**⚙ → Configurações → Downloads → Quando terminar** [When finished]) |
| When all are finished | ✅ close the app, sleep or shut down the PC (with a 30 s countdown you can cancel) |
| PC stays awake | ✅ Windows does not go to sleep in the middle of downloads |
| "Came from the internet" mark | ✅ like a file saved by the browser: Windows warns before opening downloaded programs |
| Disk full | ✅ checks the space before starting; if it runs out, pauses with a clear message and continues with "Retomar" [Resume] |
| Per-site limits | ✅ maximum connections for chosen sites (**⚙ → Limites por site** [Per-site limits]); the app also remembers what each server can take |
| Always up-to-date video support | ✅ **⚙ → Configurações → Atualizações → Suporte a vídeos** [Updates → Video support]: the latest yt-dlp, verified against its official checksum, without reinstalling |

## Videos (YouTube, Instagram, TikTok, etc.)

1. Copy the video's link.
2. In Brave, click the **Flow Downloads** icon in the extensions bar.
3. Paste the link into **Baixar vídeo** [Download video] and click the button.
4. Flow Downloads opens a window to choose the quality (1080p, 720p... or audio only).

You can also paste the video link straight into the Flow Downloads URL bar.

For this Flow Downloads uses two free tools:

- **yt-dlp** — finds the video on the sites. Flow Downloads installs it by itself: in the video window, click
  *Instalar suporte a vídeos* [Install video support] (or `pip install yt-dlp`). Sites change often; if a video
  stops working, use **⚙ → Configurações → Atualizações → Suporte a vídeos**.
- **ffmpeg** — joins video and audio. Without it, YouTube only goes up to 360p and there is no MP3 conversion.
  Flow Downloads also installs it by itself when needed (or `winget install ffmpeg`).

> Only download videos you have the right to keep — some sites, such as YouTube, do not allow it in their terms of use.

## How to use

Paste a link into the URL bar and click **Baixar** [Download] — or let the extension send the browser's downloads.

**From the source code** (for developers; the installer above needs none of this): install
Python 3.10+, download this project and open `Flow Downloads.pyw` (Windows) or run `python -m flowdl`.

### Command line

```bash
python -m flowdl https://example.com/file.zip -o C:\Downloads -c 16
```

If you interrupt it with `Ctrl+C`, run the same command again to continue where it stopped.
The command line downloads on its own (it does not use the categories, video support or the app's list).

## Browser extension

With the extension, downloads you start in the browser go straight to Flow Downloads
(including cookies, so it works on sites that need a login).

It works in Chromium-based browsers: **Brave**, Chrome, Edge, Opera, Vivaldi.

**Install in Brave**
1. Open `brave://extensions` in the address bar.
2. Turn on **Developer mode** (top right corner).
3. Click **Load unpacked** and choose the `browser-extension` folder: the installer puts it in
   `%LOCALAPPDATA%\Programs\Flow Downloads\browser-extension` (there is a Start menu shortcut,
   "Pasta da extensão do navegador", and **⚙ → Ajuda → Como instalar a extensão** [Help → How to install the extension] opens it).
4. Click the puzzle icon 🧩 in the toolbar and pin Flow Downloads (📌) to keep it at hand.

Other browsers work the same way, with a different address: `chrome://extensions`, `edge://extensions`, `opera://extensions`.

After updating Flow Downloads, click **↻ (reload)** on the extension in `brave://extensions`.
Since version 0.9.33 the app only accepts extension **0.9.15 or newer**: the link between the two uses
a secret key (each user on the computer has their own), so that no other program can make the app
download things or receive your login cookies. With an old extension, downloads stay in the browser
and the app asks you to update it.

Flow Downloads needs to be running (it can be in the background). If it is closed, the browser downloads as usual.
The extension menu can also turn download capture on or off ("OFF" appears on the icon when it is off).

**Never worse than the browser alone.** When a download starts, the extension **pauses** the browser's
download (it does not cancel it) and hands it to the app, with the browser's cookies and exact identity
(User-Agent and the other headers that protected sites, such as those behind Cloudflare, compare). Only when
the app is actually receiving the file is the browser's download swapped for the app's. If the site refuses
the app — a link that only works once, a protection page, a login — the browser **carries on with its own
download** from where it was.

**App closed?** The browser starts it by itself (the app registers with Brave, Chrome, Edge and Chromium when
it starts, for your user only). While it starts, the browser's download stays paused; if it does not
start, the browser carries on.

**What happened to the last download?** The extension menu shows it in one line, for example
"downloaded by the app ✔", "Brave downloaded it alone: the app could not (HTTP 403)" or "left to the
browser: it came from a form". Useful when a site does not work as expected.

## How the acceleration works

1. Flow Downloads asks the server for the file size and whether it accepts downloads in parts (`Range`).
2. The file is split into parts (a 1 GB file with 8 connections = 8 parts of 125 MB), each one
   downloaded by one connection and written straight into the right place — at the end there is nothing to join.
3. **Speed test:** it starts with 2 connections (4 for large files) and keeps doubling (2 → 4 → 8...)
   while the total speed rises by at least 15%. If it does not pay off (line or server at its limit), it stops
   opening connections — and tests again if the speed drops midway. If the server refuses extra connections
   (error 503/429, or 403 on some file hosts), it uses only the ones it accepts, without failing. The "Connections" value is the **maximum**.
4. **Reused connections:** each connection stays open and keeps requesting piece after piece (~2 s of
   data each), without repeating the "handshake" with the server. The first request already brings the start of the file.
5. When a connection finishes, it takes half of the largest part still missing — all of them stay busy until the end.
   **Per-server memory:** the app remembers how many connections paid off on each server (and which ones
   limit them), and the next download from that server starts right there instead of testing again.
6. **No stalling at 99%:** a connection much slower than the others is reopened (it may land on a faster
   server), and at the end the fast connections take over what the slowest one still has to receive.
7. **No hangs:** a connection that stops receiving (the server or the line went quiet without closing it) is replaced
   after 4 s if the others are receiving, or 6 s if all of them stopped — instead of waiting 30 s. Servers
   that are slow to answer are not cut off in a loop: the wait learns the server's response time.
8. **In the browser's list**, the app works near the start of the file so that the browser's progress
   follows the app's (the browser can only receive the file from the start).
9. Progress is saved in `file.part.json` (written to disk before it is recorded, to survive power cuts).

### Compare with and without Flow Downloads

```bash
python tools/benchmark.py https://example.com/installer.exe
```

Downloads the same file with 1 connection (like the browser) and with Flow Downloads, shows the speed of
each and confirms the files are identical. The gain depends on your internet and the server: it is larger
when each connection is limited by the server or by distance, and small when a single connection already
fills your internet.

If the server does not accept parts, the download uses a single connection (and cannot be resumed).

## Security and reliability

- **Login cookies only go to the right site**, as in a browser: after a redirect to another site,
  your cookies and passwords do not follow.
- **Cookies protected on disk**: encrypted with Windows' own protection (DPAPI); on other
  systems the file is readable only by your user.
- **Never mixes versions**: if the file changes on the server between a pause and the resume, the
  download starts again with the new version (If-Range), instead of joining pieces of both.
- **Expiring links** (GitHub, cloud storage): the app keeps the original link and asks for a
  new address whenever the temporary one expires.
- **Form downloads** (POST) stay with the browser, the only one that knows how to repeat them.
- **Invalid HTTPS certificate**: warns at once, with a clear message.
- **Busy server** ("try again in X seconds"): waits exactly as long as the server asks.
- **The extension reports its version**: if it is out of date, the app and the extension menu say so.
- **App ↔ extension link with a secret key**, and the extension only sends cookies after the app proves
  it has the key. Logins and cookies also do not follow a redirect to another port, or from
  https to http.
- **Command at the end of a download**: names and links with symbols (`&`, `%`, `|`, `$( )`) do not run commands.

## License and support

Flow Downloads is **freeware**: free to download and use, at home or at work, and you may
share the official installer. The source code is visible so that anyone can see what the app does, but **all
rights are reserved**: copying the code, distributing modified versions or selling the app requires the
author's permission. Full text (in Portuguese, with an English summary at the end) in [LICENSE.txt](LICENSE.txt) (also in **⚙ → Ajuda → Licença** [Help → License]).

Third-party components, under their own licenses: Python and Tcl/Tk (included), yt-dlp (included,
public domain), libtorrent (BSD, downloaded only if you turn on torrents) and FFmpeg (LGPL/GPL,
downloaded only if you turn on videos).

**Found a problem or have an idea?** **⚙ → Ajuda → Reportar um problema** [Help → Report a problem] opens the
project's form on GitHub (needs a free GitHub account), with the app version already filled in.
You can also go straight to [Issues](https://github.com/zivolabs/Flow-Downloads/issues). If the
problem is not obvious, attach the report from **⚙ → Ajuda → Exportar relatório** [Help → Export report] (it contains no links,
passwords or cookies).

If the app is useful to you, you can support its development with a donation (Ko-fi) — it is voluntary and helps
keep improving it.

## Tests

```bash
python -m unittest tests.test_engine tests.test_features tests.test_video tests.test_service  # engine, video, service
python -m unittest tests.test_gui                     # interface (needs a screen; on Linux: xvfb-run)
node tests/e2e/extension.e2e.js                       # extension in a real Chromium (Playwright + xdotool)
python tests/e2e/system_e2e.py                        # power cuts, unstable internet, Ctrl+C, resource use... (Linux)
```

## Structure

```
flowdl/service.py     background service (light, no periodic checks)
flowdl/engine.py      download engine (connections, segmentation, resume)
flowdl/manager.py     queue and download list saved to disk
flowdl/gui.py         graphical interface (Tkinter), created only when needed
flowdl/cli.py         command line
flowdl/bridge.py      minimal local server (127.0.0.1:17890) that receives links from the extension
flowdl/grabber.py     site file grabber
flowdl/video.py       video/audio downloads (yt-dlp)
flowdl/scheduler.py   scheduler
flowdl/limiter.py     speed limiter
flowdl/autostart.py   start with the computer
browser-extension/    browser extension
assets/logo.png       logo
tests/                automated tests (python -m unittest)
```

Settings are kept in `%APPDATA%\FlowDownloads` (Windows) or `~/.config/FlowDownloads` (Linux/macOS).
