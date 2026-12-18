"""Video streams (HLS .m3u8 and DASH .mpd) downloaded by the app itself, without yt-dlp.

A stream is a list of small pieces (segments). The app reads the list, offers the qualities
(and the audio tracks), downloads the pieces in parallel (several connections, like any
download) and joins them into one file:
- fMP4 pieces (the modern kind): init + pieces = a playable .mp4, nothing else needed;
- MPEG-TS pieces: joined into a .ts (plays in VLC), turned into .mp4 when ffmpeg is there;
- separate audio, or pieces encrypted with AES-128 (the HLS standard key, not DRM): ffmpeg
  joins / decrypts them (the app can install it: Configurações -> Atualizações).
Live streams (no end) and DRM-protected ones (Widevine, PlayReady, FairPlay: Netflix & co.)
are not downloadable, and the window says so.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from collections import deque

from . import net
from .engine import _NAME_LOCK, Status, sanitize_filename, unique_path
from .limiter import GLOBAL_LIMITER, RateLimiter

MAX_PLAYLIST = 16 * 1024 * 1024
MAX_SEGMENTS = 100000
TIMEOUT = 30
TRIES = 6


class StreamError(Exception):
    """Something the user is told plainly (live stream, DRM, no ffmpeg...)."""


# ------------------------------------------------------------------ reading the lists
def _attrs(text: str) -> dict:
    """HLS attribute list: KEY=VALUE,KEY="quoted, value"."""
    out = {}
    for m in re.finditer(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)', text):
        out[m.group(1)] = m.group(3) if m.group(3) is not None else m.group(2)
    return out


def _fetch_text(url: str, headers: dict, cookies: dict | None) -> tuple[str, str]:
    conn = net.Connection(TIMEOUT)
    try:
        resp = conn.get(url, headers, cookies=cookies)
        data = resp.read(MAX_PLAYLIST)
        return resp.url, data.decode("utf-8", "replace")
    finally:
        conn.close()


def parse_hls_master(text: str, base: str) -> dict:
    """{"variants": [{url, bandwidth, height, codecs, audio}], "audio": {group: [{url, name, lang, default}]}}"""
    variants, audio = [], {}
    lines = [line.strip() for line in text.splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            a = _attrs(line.split(":", 1)[1])
            uri = next((u for u in lines[i + 1:] if u and not u.startswith("#")), None)
            if not uri:
                continue
            res = a.get("RESOLUTION", "")
            height = int(res.split("x")[1]) if "x" in res and res.split("x")[1].isdigit() else 0
            variants.append({"url": urllib.parse.urljoin(base, uri), "bandwidth": int(a.get("BANDWIDTH", "0") or 0),
                             "height": height, "codecs": a.get("CODECS", ""), "audio": a.get("AUDIO")})
        elif line.startswith("#EXT-X-MEDIA:"):
            a = _attrs(line.split(":", 1)[1])
            if a.get("TYPE") == "AUDIO" and a.get("URI"):
                audio.setdefault(a.get("GROUP-ID", ""), []).append(
                    {"url": urllib.parse.urljoin(base, a["URI"]), "name": a.get("NAME", ""),
                     "lang": a.get("LANGUAGE", ""), "default": a.get("DEFAULT") == "YES"})
    return {"variants": variants, "audio": audio}


def parse_hls_media(text: str, base: str) -> dict:
    """{"segments": [{url, range, key}], "init": {url, range} | None, "live": bool, "drm": bool}"""
    segments, init, key, drm = [], None, None, False
    byterange, next_offset = None, 0
    seq = 0
    for line in (x.strip() for x in text.splitlines()):
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                seq = int(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("#EXT-X-KEY:"):
            a = _attrs(line.split(":", 1)[1])
            method = a.get("METHOD", "NONE")
            if method == "NONE":
                key = None
            elif method == "AES-128" and a.get("URI") and a.get("KEYFORMAT", "identity") == "identity":
                key = {"method": method, "uri": urllib.parse.urljoin(base, a["URI"]), "iv": a.get("IV")}
            else:
                drm = True  # (SAMPLE-AES, Widevine / FairPlay key formats: protected on purpose)
        elif line.startswith("#EXT-X-MAP:"):
            a = _attrs(line.split(":", 1)[1])
            rng = None
            if a.get("BYTERANGE"):
                n, _, o = a["BYTERANGE"].partition("@")
                rng = (int(o or 0), int(o or 0) + int(n) - 1)
            init = {"url": urllib.parse.urljoin(base, a["URI"]), "range": rng}
        elif line.startswith("#EXT-X-BYTERANGE:"):
            n, _, o = line.split(":", 1)[1].partition("@")
            start = int(o) if o else next_offset
            byterange = (start, start + int(n) - 1)
            next_offset = start + int(n)
        elif line and not line.startswith("#"):
            segments.append({"url": urllib.parse.urljoin(base, line), "range": byterange,
                             "key": dict(key, seq=seq) if key else None})
            byterange = None
            seq += 1
    return {"segments": segments[:MAX_SEGMENTS], "init": init,
            "live": "#EXT-X-ENDLIST" not in text and "#EXT-X-PLAYLIST-TYPE:VOD" not in text, "drm": drm}


def _ns(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _dur(text: str | None) -> float:
    """ISO 8601 duration (PT1H2M3.5S) in seconds."""
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", text or "")
    if not m:
        return 0.0
    d, h, mi, s = (float(x) if x else 0.0 for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def parse_dash(text: str, base: str) -> dict:
    """{"video": [rep], "audio": [rep], "live": bool, "drm": bool}; rep = {id, bandwidth,
    height, codecs, init, segments: [url...]} (SegmentTemplate with $Number$ / $Time$ and a
    SegmentTimeline, SegmentList, or one file per representation)."""
    root = ET.fromstring(text)
    live = root.get("type") == "dynamic"
    total = _dur(root.get("mediaPresentationDuration"))
    out = {"video": [], "audio": [], "live": live, "drm": False}

    def base_of(el, current):
        b = next((c for c in el if _ns(c.tag) == "BaseURL"), None)
        return urllib.parse.urljoin(current, (b.text or "").strip()) if b is not None and b.text else current

    mpd_base = base_of(root, base)
    for period in (c for c in root if _ns(c.tag) == "Period"):
        pbase = base_of(period, mpd_base)
        pdur = _dur(period.get("duration")) or total
        for aset in (c for c in period if _ns(c.tag) == "AdaptationSet"):
            if any(_ns(c.tag) == "ContentProtection" for c in aset.iter()):
                out["drm"] = True
                continue
            abase = base_of(aset, pbase)
            kind_a = (aset.get("contentType") or aset.get("mimeType") or "").split("/")[0]
            atmpl = next((c for c in aset if _ns(c.tag) == "SegmentTemplate"), None)
            for rep in (c for c in aset if _ns(c.tag) == "Representation"):
                kind = kind_a or (rep.get("mimeType") or "").split("/")[0]
                if kind not in ("video", "audio"):
                    continue
                rbase = base_of(rep, abase)
                rid, bw = rep.get("id", ""), int(rep.get("bandwidth", "0") or 0)
                tmpl = next((c for c in rep if _ns(c.tag) == "SegmentTemplate"), None) or atmpl
                slist = next((c for c in rep if _ns(c.tag) == "SegmentList"), None)
                init, segs = None, []

                def fill(t, number=None, time_=None):
                    def sub(m):
                        name, fmt = m.group(1), m.group(2)
                        val = {"RepresentationID": rid, "Bandwidth": bw, "Number": number, "Time": time_}.get(name)
                        if val is None:
                            return m.group(0)
                        return (fmt % val) if fmt and name != "RepresentationID" else str(val)
                    # (a width of at most 2 digits: $Number%0999999999d$ would build a huge string)
                    return re.sub(r"\$(RepresentationID|Bandwidth|Number|Time)(%0\d{1,2}d)?\$", sub, t).replace("$$", "$")
                if tmpl is not None:
                    if tmpl.get("initialization"):
                        init = urllib.parse.urljoin(rbase, fill(tmpl.get("initialization")))
                    media = tmpl.get("media", "")
                    start = int(tmpl.get("startNumber", "1"))
                    timescale = int(tmpl.get("timescale", "1"))
                    timeline = next((c for c in tmpl if _ns(c.tag) == "SegmentTimeline"), None)
                    if timeline is not None:
                        t, n = 0, start
                        for s in (c for c in timeline if _ns(c.tag) == "S"):
                            t = int(s.get("t", t))
                            d, r = int(s.get("d", "0")), int(s.get("r", "0"))
                            # (r="99999999999" must not list them all: stop at the cap)
                            for _ in range(min(r + 1, MAX_SEGMENTS - len(segs))):
                                segs.append(urllib.parse.urljoin(rbase, fill(media, n, t)))
                                t += d
                                n += 1
                    elif tmpl.get("duration") and pdur:
                        count = int(-(-pdur * timescale // int(tmpl.get("duration"))))
                        segs = [urllib.parse.urljoin(rbase, fill(media, start + i)) for i in range(min(count, MAX_SEGMENTS))]
                elif slist is not None:
                    ini = next((c for c in slist if _ns(c.tag) == "Initialization"), None)
                    if ini is not None and ini.get("sourceURL"):
                        init = urllib.parse.urljoin(rbase, ini.get("sourceURL"))
                    segs = [urllib.parse.urljoin(rbase, c.get("media")) for c in slist
                            if _ns(c.tag) == "SegmentURL" and c.get("media")]
                else:
                    segs = [rbase]  # one file per representation (the BaseURL)
                out[kind].append({"id": rid, "bandwidth": bw, "height": int(rep.get("height", "0") or 0),
                                  "codecs": rep.get("codecs", aset.get("codecs", "")), "init": init,
                                  "segments": segs[:MAX_SEGMENTS]})
        break  # (the first period: multi-period streams are mostly ads)
    return out


def options(url: str, headers: dict | None = None, cookies: dict | None = None) -> list[dict]:
    """The qualities of a stream, best first: [{label, kind, video, audio}] where video / audio
    are what StreamTask needs. Raises StreamError when it cannot be downloaded (live, DRM)."""
    headers = dict(headers or {})
    final, text = _fetch_text(url, headers, cookies)
    if text.lstrip().startswith("#EXTM3U"):
        if "#EXT-X-STREAM-INF" in text:
            master = parse_hls_master(text, final)
            out = []
            for v in sorted(master["variants"], key=lambda v: (v["height"], v["bandwidth"]), reverse=True):
                group = master["audio"].get(v["audio"] or "", [])
                audio = next((a for a in group if a["default"]), group[0] if group else None)
                label = (f"{v['height']}p" if v["height"] else "qualidade") + \
                    (f" · {v['bandwidth'] / 1e6:.1f} Mb/s" if v["bandwidth"] else "")
                out.append({"label": label, "kind": "hls", "video": v["url"], "audio": audio["url"] if audio else None})
            if not out:
                raise StreamError("lista de qualidades vazia")
            return out
        media = parse_hls_media(text, final)
        if media["drm"]:
            raise StreamError("este vídeo está protegido (DRM): não é possível baixá-lo")
        if media["live"]:
            raise StreamError("é uma transmissão em direto: não tem fim para baixar")
        return [{"label": "única qualidade", "kind": "hls", "video": final, "audio": None}]
    if "<MPD" in text:
        dash = parse_dash(text, final)
        if dash["live"]:
            raise StreamError("é uma transmissão em direto: não tem fim para baixar")
        if not dash["video"] and not dash["audio"]:
            raise StreamError("este vídeo está protegido (DRM): não é possível baixá-lo" if dash["drm"]
                              else "não encontrei vídeo neste .mpd")
        best_audio = max(dash["audio"], key=lambda r: r["bandwidth"], default=None)
        out = []
        for v in sorted(dash["video"], key=lambda r: (r["height"], r["bandwidth"]), reverse=True):
            out.append({"label": (f"{v['height']}p" if v["height"] else "vídeo") + f" · {v['bandwidth'] / 1e6:.1f} Mb/s",
                        "kind": "dash", "video": {"url": final, "id": v["id"]},
                        "audio": {"url": final, "id": best_audio["id"]} if best_audio else None})
        if best_audio:
            out.append({"label": "só áudio", "kind": "dash", "video": None,
                        "audio": {"url": final, "id": best_audio["id"]}})
        return out
    raise StreamError("não é uma lista de vídeo (.m3u8 / .mpd)")


def find_ffmpeg() -> str | None:
    from .video import ffmpeg_dir
    folder = ffmpeg_dir()
    if not folder:
        return None
    exe = os.path.join(folder, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    return exe if os.path.isfile(exe) else shutil.which("ffmpeg")


# ------------------------------------------------------------------ the download
class StreamTask:
    """Same interface as engine.DownloadTask (list, details, pause / resume, saved list)."""

    kind = "stream"

    def __init__(self, url: str, dest_dir: str, choice: dict, title: str | None = None,
                 connections: int = 8, task_id: str | None = None, headers: dict | None = None,
                 cookies: dict | None = None, speed_limit: int = 0):
        self.id = task_id or "s" + uuid.uuid4().hex[:15]
        self.url = url
        self.dest_dir = dest_dir
        self.choice = choice
        self.connections = max(1, min(16, int(connections)))
        self.headers = dict(headers or {})
        self.cookies = cookies
        ext = ".m4a" if choice.get("video") is None else ".mp4"
        self.filename = sanitize_filename((title or "video") + ext)
        self.path: str | None = None
        self.size: int | None = None
        self.downloaded = 0
        self.speed = 0.0
        self.status = Status.QUEUED
        self.error: str | None = None
        self.resumable = True
        self.added_at = time.time()
        self.limiter = RateLimiter(speed_limit)
        self.connection_note = ""
        self.check = ""
        self.after_ran = False
        self.expected_hash = None
        self.mark_internet = True
        self.pieces_total = 0
        self.pieces_done = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._samples: deque = deque()
        self._active = 0
        self.on_done = None
        self.on_change = None

    @property
    def progress(self) -> float:
        if self.status == Status.COMPLETED:
            return 1.0
        return self.pieces_done / self.pieces_total if self.pieces_total else 0.0

    @property
    def eta(self) -> float | None:
        if not self.pieces_done or self.speed <= 0 or not self.pieces_total:
            return None
        per_piece = self.downloaded / self.pieces_done
        return (self.pieces_total - self.pieces_done) * per_piece / self.speed

    @property
    def active_connections(self) -> int:
        return self._active

    @property
    def category(self) -> str:
        return "Músicas" if self.choice.get("video") is None else "Vídeos"

    @property
    def speed_limit(self) -> int:
        return int(self.limiter.rate)

    @speed_limit.setter
    def speed_limit(self, value: int) -> None:
        self.limiter.rate = max(0, int(value))

    @property
    def work_dir(self) -> str:
        return os.path.join(self.dest_dir, f".{self.id}.partes")

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running() and self._stop.is_set():
            self._thread.join(10)
        if self.is_running() or self.status == Status.COMPLETED:
            return
        self._stop.clear()
        self.error = None
        self.status = Status.CONNECTING
        self._thread = threading.Thread(target=self._run, name=f"stream-{self.id}", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        if self.is_running():
            self._stop.set()
        elif self.status in (Status.QUEUED, Status.CONNECTING):
            self.status = Status.PAUSED

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def diagnostic(self) -> str:
        from .engine import host_of
        return (f"Transmissão ({self.choice.get('kind')}) {host_of(self.url)}  estado: {self.status}"
                + (f"  erro: {self.error}" if self.error else "")
                + f"\npartes: {self.pieces_done}/{self.pieces_total}  ligações: {self.connections}")

    def to_dict(self) -> dict:
        from . import vault
        return {"kind": self.kind, "id": self.id, "url": self.url, "dest_dir": self.dest_dir,
                "choice": self.choice, "filename": self.filename, "path": self.path, "size": self.size,
                "downloaded": self.downloaded, "status": self.status, "added_at": self.added_at,
                "connections": self.connections, "headers": self.headers,
                "cookies": vault.protect_cached(self.cookies) if self.cookies else None,
                "speed_limit": self.speed_limit, "check": self.check}

    @classmethod
    def from_dict(cls, d: dict) -> "StreamTask":
        from . import vault
        if not isinstance(d.get("choice"), dict) or not isinstance(d.get("url"), str):
            raise ValueError("damaged stream entry")
        t = cls(d["url"], d["dest_dir"], d["choice"], None, d.get("connections", 8), d.get("id"),
                d.get("headers") if isinstance(d.get("headers"), dict) else None,
                vault.unprotect(d.get("cookies"), None), d.get("speed_limit", 0))
        t.filename = d.get("filename") or t.filename
        t.path, t.size = d.get("path"), d.get("size")
        t.downloaded = d.get("downloaded", 0) if isinstance(d.get("downloaded"), int) else 0
        t.added_at = d.get("added_at", t.added_at)
        t.after_ran = d.get("status") == Status.COMPLETED
        status = d.get("status")
        t.status = status if status in (Status.COMPLETED, Status.ERROR) else Status.PAUSED
        return t

    # -- the work
    def _tracks(self) -> list[dict]:
        """[{name, init, segments: [{url, range, key}]}] for the chosen video and audio."""
        c, tracks = self.choice, []
        if c["kind"] == "hls":
            for name, url in (("video", c.get("video")), ("audio", c.get("audio"))):
                if not url:
                    continue
                final, text = _fetch_text(url, self.headers, self.cookies)
                media = parse_hls_media(text, final)
                if media["drm"]:
                    raise StreamError("este vídeo está protegido (DRM): não é possível baixá-lo")
                if media["live"]:
                    raise StreamError("é uma transmissão em direto: não tem fim para baixar")
                tracks.append({"name": name, "init": media["init"], "segments": media["segments"]})
        else:
            final, text = _fetch_text(self.url if not c.get("video") else c["video"]["url"], self.headers, self.cookies)
            dash = parse_dash(text, final)
            for name in ("video", "audio"):
                want = c.get(name)
                if not want:
                    continue
                rep = next((r for r in dash[name] if r["id"] == want["id"]), None)
                if rep is None:
                    raise StreamError("esta qualidade já não existe no servidor")
                tracks.append({"name": name, "init": {"url": rep["init"], "range": None} if rep["init"] else None,
                               "segments": [{"url": u, "range": None, "key": None} for u in rep["segments"]]})
        return tracks

    def _get(self, conn: net.Connection, url: str, rng, out=None, limit: int = 1 << 20) -> bytes:
        """A piece goes straight to ``out`` (a file: a piece can be a whole video of several
        GB). Without ``out`` (an AES key), at most ``limit`` bytes are kept in memory."""
        resp = conn.get(url, self.headers, rng[0] if rng else None, rng[1] if rng else None, cookies=self.cookies)
        chunks, kept = [], 0
        while True:
            if self._stop.is_set():
                raise InterruptedError()
            data = resp.read1(256 * 1024)
            if not data:
                break
            if out is not None:
                out.write(data)
            elif kept < limit:
                chunks.append(data[:limit - kept])
                kept += len(chunks[-1])
            self._count(len(data))
        return b"".join(chunks)

    def _count(self, n: int) -> None:
        now = time.monotonic()
        with self._lock:
            self.downloaded += n
            self._samples.append((now, self.downloaded))
            while self._samples and now - self._samples[0][0] > 3:
                self._samples.popleft()
            if len(self._samples) > 1 and now > self._samples[0][0]:
                self.speed = (self._samples[-1][1] - self._samples[0][1]) / (now - self._samples[0][0])
        delay = max(GLOBAL_LIMITER.reserve(n), self.limiter.reserve(n))
        if delay > 0:
            self._stop.wait(delay)

    def _run(self) -> None:
        try:
            tracks = self._tracks()
            os.makedirs(self.work_dir, exist_ok=True)
            jobs = []  # (file, url, range)
            for tr in tracks:
                if tr["init"]:
                    jobs.append((os.path.join(self.work_dir, f"{tr['name']}_init"), tr["init"]["url"], tr["init"]["range"]))
                for i, seg in enumerate(tr["segments"]):
                    jobs.append((os.path.join(self.work_dir, f"{tr['name']}_{i:06d}"), seg["url"], seg["range"]))
            self.pieces_total = len(jobs)
            todo = deque(j for j in jobs if not os.path.exists(j[0]))
            self.pieces_done = len(jobs) - len(todo)
            self.downloaded = sum(os.path.getsize(j[0]) for j in jobs if os.path.exists(j[0]))
            self.status = Status.DOWNLOADING
            errors: list = []

            def worker():
                conn = net.Connection(TIMEOUT)
                try:
                    while not self._stop.is_set() and not errors:
                        with self._lock:
                            if not todo:
                                return
                            path, url, rng = todo.popleft()
                        tmp = path + ".tmp"
                        for attempt in range(1, TRIES + 1):
                            try:
                                with open(tmp, "wb") as f:
                                    self._get(conn, url, rng, out=f)
                                break
                            except InterruptedError:
                                return
                            except (OSError, net.HTTPError, Exception) as exc:  # noqa: BLE001
                                conn.close()
                                if attempt == TRIES or (isinstance(exc, net.HTTPError) and exc.code in (401, 403, 404, 410)):
                                    errors.append(exc)
                                    return
                                self._stop.wait(min(2 ** attempt, 20))
                        os.replace(tmp, path)  # (a piece is either whole or absent)
                        with self._lock:
                            self.pieces_done += 1
                finally:
                    conn.close()
            threads = [threading.Thread(target=worker, daemon=True) for _ in range(self.connections)]
            for t in threads:
                t.start()
            while any(t.is_alive() for t in threads):
                self._active = sum(t.is_alive() for t in threads)
                time.sleep(0.3)
            self._active = 0
            if self._stop.is_set():
                self.status = Status.PAUSED
                return
            if errors:
                raise errors[0]
            self._join(tracks)
            shutil.rmtree(self.work_dir, ignore_errors=True)
            self.status = Status.COMPLETED
        except StreamError as exc:
            self.error, self.status = str(exc), Status.ERROR
        except Exception as exc:  # noqa: BLE001 - always a status for the window
            if self._stop.is_set():
                self.status = Status.PAUSED
            else:
                self.error = f"{type(exc).__name__}: {exc}"[:200]
                self.status = Status.ERROR
        finally:
            self.speed = 0.0
            if self.on_done:
                self.on_done(self)

    def _join(self, tracks: list[dict]) -> None:
        """The pieces into one playable file (see the module's notes)."""
        self.connection_note = "a juntar as partes"
        os.makedirs(self.dest_dir, exist_ok=True)
        with _NAME_LOCK:
            final = unique_path(os.path.join(self.dest_dir, self.filename))
            open(final + ".part", "ab").close()
        try:
            joined = {}
            for tr in tracks:
                names = ([f"{tr['name']}_init"] if tr["init"] else []) + \
                        [f"{tr['name']}_{i:06d}" for i in range(len(tr["segments"]))]
                out = os.path.join(self.work_dir, f"{tr['name']}.joined")
                encrypted = any(s["key"] for s in tr["segments"])
                if encrypted:
                    out = self._decrypt(tr, out)
                else:
                    with open(out, "wb") as dst:
                        for n in names:
                            with open(os.path.join(self.work_dir, n), "rb") as src:
                                shutil.copyfileobj(src, dst, 1024 * 1024)
                joined[tr["name"]] = (out, bool(tr["init"]) or encrypted)
            ffmpeg = find_ffmpeg()
            fmp4 = all(is_mp4 for _p, is_mp4 in joined.values())
            if len(joined) == 2 or not fmp4:
                if ffmpeg is None:
                    if len(joined) == 1:  # MPEG-TS without ffmpeg: kept as .ts (VLC plays it)
                        final_ts = os.path.splitext(final)[0] + ".ts"
                        os.replace(next(iter(joined.values()))[0], final_ts)
                        os.remove(final + ".part")
                        self.path, self.filename = final_ts, os.path.basename(final_ts)
                        self.size = os.path.getsize(final_ts)
                        return
                    raise StreamError("o vídeo e o áudio vêm separados: é preciso o ffmpeg para os juntar "
                                      "(Configurações → Atualizações → ffmpeg)")
                cmd = [ffmpeg, "-loglevel", "error", "-y"]
                for p, _m in joined.values():
                    cmd += ["-i", p]
                cmd += ["-map", "0"] + (["-map", "1"] if len(joined) == 2 else []) + ["-c", "copy", final + ".part.mp4"]
                done = subprocess.run(cmd, capture_output=True, timeout=3600,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if done.returncode != 0:
                    raise StreamError("o ffmpeg não conseguiu juntar o vídeo: " +
                                      done.stderr.decode("utf-8", "replace")[-200:])
                os.replace(final + ".part.mp4", final)
            else:
                os.replace(next(iter(joined.values()))[0], final)
            try:
                os.remove(final + ".part")
            except OSError:
                pass
            self.path, self.filename = final, os.path.basename(final)
            self.size = os.path.getsize(final)
            if self.mark_internet:
                from .system import mark_from_internet
                mark_from_internet(final, self.url)
        finally:
            self.connection_note = ""

    def _decrypt(self, tr: dict, out: str) -> str:
        """AES-128 pieces (the HLS standard, not DRM): ffmpeg decrypts them from a local list."""
        ffmpeg = find_ffmpeg()
        if ffmpeg is None:
            raise StreamError("este vídeo vem encriptado (AES-128): é preciso o ffmpeg para o abrir "
                              "(Configurações → Atualizações → ffmpeg)")
        keys: dict[str, str] = {}
        conn = net.Connection(TIMEOUT)
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:60", "#EXT-X-MEDIA-SEQUENCE:0"]
        try:
            if tr["init"]:
                lines.append(f'#EXT-X-MAP:URI="{os.path.join(self.work_dir, tr["name"] + "_init")}"')
            last = None
            for i, seg in enumerate(tr["segments"]):
                k = seg["key"]
                if k and k["uri"] not in keys:
                    kpath = os.path.join(self.work_dir, f"key{len(keys)}.key")
                    with open(kpath, "wb") as f:
                        f.write(self._get(conn, k["uri"], None, limit=16))
                    keys[k["uri"]] = kpath
                tag = (f'#EXT-X-KEY:METHOD=AES-128,URI="{keys[k["uri"]]}"' + (f',IV={k["iv"]}' if k.get("iv") else
                                                                         f',IV=0x{k["seq"]:032x}')) if k else "#EXT-X-KEY:METHOD=NONE"
                if tag != last:
                    lines.append(tag)
                    last = tag
                lines += ["#EXTINF:1,", os.path.join(self.work_dir, f"{tr['name']}_{i:06d}")]
        finally:
            conn.close()
        lines.append("#EXT-X-ENDLIST")
        local = os.path.join(self.work_dir, f"{tr['name']}.m3u8")
        with open(local, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        out = out + (".mp4" if tr["init"] else ".ts")
        done = subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-allowed_extensions", "ALL",
                               "-protocol_whitelist", "file,crypto", "-i", local, "-c", "copy", out],
                              capture_output=True, timeout=3600,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode != 0:
            raise StreamError("o ffmpeg não conseguiu desencriptar: " + done.stderr.decode("utf-8", "replace")[-200:])
        return out

