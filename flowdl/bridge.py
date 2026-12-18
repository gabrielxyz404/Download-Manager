"""Tiny local HTTP server that receives downloads from the browser extension.

Written directly on sockets (instead of http.server) so the background process
stays small: it sleeps in accept() and uses no CPU until the browser calls.

Listens only on 127.0.0.1. Requests must carry the ``X-FlowDL`` header and must
come from our extension (or a program on this computer), so websites cannot push downloads.
Every request except /ping must also carry this user's secret key (``X-FlowDL-Key``, see
``bridge_key``): other users and programs of the computer cannot command the app.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import threading
from urllib.parse import urlsplit
from typing import Callable

DEFAULT_PORT = 17890
# The oldest extension that understands this app (original + final link, per-site cookies,
# form downloads left to the browser, the download shown in the browser's list).
# 0.9.15: sends the secret key (older extensions are refused: the app asks to update them).
MIN_EXTENSION_VERSION = "0.9.15"
KEY_FILE = "bridge.key"


def bridge_key() -> str:
    """This user's secret for talking to the app: made once, in a file only this user can read
    (the extension gets it through native messaging; programs of this user read the file)."""
    from .paths import config_dir
    path = config_dir() / KEY_FILE
    for _ in range(3):
        try:
            key = path.read_text(encoding="ascii").strip()
            if len(key) >= 32:
                return key
            path.unlink()  # (empty or cut: made again)
        except FileNotFoundError:
            pass
        except (OSError, UnicodeDecodeError):
            try:
                path.unlink()
            except OSError:
                pass
        key = secrets.token_urlsafe(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            continue  # another process made it at the same moment: read that one
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(key)
        return key
    raise OSError("não consegui criar a chave da ligação com o navegador")


def key_proof(key: str, nonce: str) -> str:
    """The app shows it has the key without sending it: HMAC-SHA256(key, nonce)."""
    return hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()


def version_tuple(text: str | None) -> tuple:
    try:
        return tuple(int(p) for p in (text or "").split("-")[0].split("."))
    except ValueError:
        return ()


def extension_ok(headers: dict) -> bool:
    """Extensions before 0.5.0 send no version: those count as too old."""
    return version_tuple(headers.get("x-flowdl-ext")) >= version_tuple(MIN_EXTENSION_VERSION)
MAX_HEADER = 64 * 1024
MAX_BODY = 2_000_000
MAX_FORM = 1_000_000  # a form's POST body the app repeats (bigger ones, uploads: the browser keeps them)
REASONS = {200: "OK", 204: "No Content", 400: "Bad Request", 403: "Forbidden", 404: "Not Found",
           500: "Internal Server Error"}


def _video_item(data: dict) -> dict:
    page = str(data.get("page", ""))
    if not page.startswith(("http://", "https://")):
        raise ValueError("página inválida")
    media = []
    for m in data.get("media") or []:
        url = str(m.get("url", ""))
        if url.startswith(("http://", "https://")):
            media.append({"url": url, "mime": str(m.get("mime", "")),
                          "size": int(m.get("size") or 0), "hls": bool(m.get("hls"))})
    jar = [c for c in data.get("cookie_jar") or [] if isinstance(c, dict)]
    return {"kind": "video", "page": page, "title": str(data.get("title", ""))[:300],
            "media": media[:30], "cookie_jar": jar[:300]}


def _header_value(value) -> str | None:
    """A header value from the extension: one line of printable text, or nothing."""
    text = str(value or "").strip()
    if not text or len(text) > 512 or any(c in text for c in "\r\n\0"):
        return None
    return text


# Other headers the browser sent with the download that the app repeats (protected sites
# compare them). Nothing that changes what is asked (Range, Host, cookies...).
BROWSER_HEADERS = ("accept", "sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform", "sec-fetch-dest",
                   "sec-fetch-mode", "sec-fetch-site", "sec-fetch-user", "upgrade-insecure-requests", "dnt")


def _browser_headers(value) -> dict:
    if not isinstance(value, dict):
        return {}
    out = {}
    for name, v in value.items():
        name = str(name).lower()
        clean = _header_value(v)
        if name in BROWSER_HEADERS and clean:
            out["-".join(p.capitalize() for p in name.split("-"))] = clean
    return out


def _expected(size, mime) -> dict | None:
    try:
        size = int(size or 0)
    except (TypeError, ValueError, OverflowError):
        size = 0
    mime = (_header_value(mime) or "").split(";")[0].strip().lower()
    if size <= 0 and not mime:
        return None
    return {"size": max(0, size), "type": mime}


def _torrent_item(data: dict, local: bool) -> dict:
    """A torrent to add: a magnet link, a .torrent link, or (from a program on this computer:
    Windows opening a file) a .torrent file. The app shows its files before anything starts."""
    from .torrent import is_magnet
    source = str(data.get("source") or data.get("url") or "").strip()
    if len(source) > 8192:
        raise ValueError("link grande demais")
    low = source.lower().split("?")[0].split("#")[0]
    if is_magnet(source):
        pass
    elif low.startswith(("http://", "https://")) and low.endswith(".torrent"):
        urlsplit(source).port  # (raises ValueError for a broken address)
    elif local and low.endswith(".torrent") and os.path.isfile(source):
        source = os.path.abspath(source)
    else:
        raise ValueError("não é um torrent")
    return {"kind": "torrent", "source": source}


def _download_item(data: dict) -> dict:
    url = str(data.get("url", ""))
    if url[:7].lower() == "magnet:":  # (right-click → Baixar com Flow Downloads on a magnet link)
        return _torrent_item({"source": url}, local=False)
    ftp = url.lower().startswith(("ftp://", "ftps://"))  # (from the right-click menu: browsers no longer open them)
    if not url.startswith(("http://", "https://")) and not ftp:
        raise ValueError("url inválida")
    parts = urlsplit(url)  # raises ValueError for a broken address ("http://[::1/x")
    if not parts.hostname:
        raise ValueError("url inválida")
    parts.port  # (raises ValueError for a bad port)
    text = lambda v: v if isinstance(v, str) and v else None
    final = str(data.get("final_url") or "")
    by_host = data.get("cookies_by_host") or {}
    item = {"url": url, "filename": text(data.get("filename")),
            "referrer": text(data.get("referrer")), "cookies": text(data.get("cookies")),
            # where the link led in the browser (may be a short-lived signed address)
            "final_url": final if final.startswith(("http://", "https://")) else None,
            # the Cookie header the browser sent to each site, as observed by the extension
            "cookies_by_host": {str(k).lower(): str(v) for k, v in by_host.items() if v}
            if isinstance(by_host, dict) else {},
            # the browser's own identity: sites behind Cloudflare & co. tie their cookies to it
            "user_agent": _header_value(data.get("user_agent")),
            "accept_language": _header_value(data.get("accept_language")),
            "browser_headers": _browser_headers(data.get("browser_headers")),
            # what the browser itself received: the app must get the same file
            "expect": _expected(data.get("browser_size"), data.get("browser_type"))}
    method = str(data.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        raise ValueError("método não suportado")
    if method == "POST":
        # A file made by a form: the app repeats the POST exactly (see DownloadTask.post).
        import base64
        import binascii
        try:
            body = base64.b64decode(str(data.get("body_b64") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("corpo do formulário inválido") from None
        if len(body) > MAX_FORM:
            raise ValueError("formulário grande demais")
        origin = _header_value(data.get("origin")) or ""
        item["post"] = {"body": body, "type": _header_value(data.get("content_type"))
                        or "application/x-www-form-urlencoded",
                        # (sites check that a form came from their own page)
                        "origin": origin if origin.startswith(("http://", "https://")) else ""}
    if data.get("mirror") and not ftp:  # (an FTP download is not streamed to the browser)
        # The extension wants to show this download in the browser too: it will ask about
        # this request id until the download starts (or is cancelled in the app).
        item["rid"] = secrets.token_urlsafe(12)
    return item


def origin_allowed(origin: str) -> bool:
    """Only our extension (its ID is fixed by the "key" in its manifest) or a program on this
    computer (no Origin at all) may talk to the app. Not "null": a web page can send that
    (a sandboxed iframe, a data: page) and would otherwise be let in."""
    from .nativehost import EXTENSION_ID
    return origin == "" or origin.rstrip("/") == f"chrome-extension://{EXTENSION_ID}"


def handle_request(method: str, path: str, headers: dict, body: bytes,
                   on_add: Callable[[dict], None], api=None, key: str | None = None,
                   on_outdated: Callable[[], None] | None = None) -> tuple[int, dict]:
    """``key``: the secret every request but /ping must carry (the bridge always gives it).
    ``on_outdated``: called when our extension, too old to know the key, is refused."""
    origin = headers.get("origin", "")
    if not origin_allowed(origin) or headers.get("x-flowdl") != "1":
        return 403, {"ok": False}
    if method == "GET" and path == "/ping":
        from . import __version__
        answer = {"app": "flowdl", "ok": True, "version": __version__,
                  "extension_ok": extension_ok(headers), "min_extension": MIN_EXTENSION_VERSION}
        nonce = str(headers.get("x-flowdl-nonce", ""))
        if key and 8 <= len(nonce) <= 128:
            answer["proof"] = key_proof(key, nonce)
        return 200, answer
    if key is not None and not hmac.compare_digest(str(headers.get("x-flowdl-key", "")).encode(), key.encode()):
        if origin and not extension_ok(headers) and on_outdated is not None:
            on_outdated()  # (the app asks the user to update it; the browser keeps the download)
        return 403, {"ok": False, "error": "chave"}
    if api is not None and (path.startswith("/request/") or path in ("/control", "/mirror-done", "/check", "/site")):
        try:
            data = json.loads(body or b"{}") if method == "POST" else {}
        except (ValueError, RecursionError):
            return 400, {"ok": False}
        if not isinstance(data, dict):
            return 400, {"ok": False}
        return api(method, path, data)
    if method != "POST" or path not in ("/add", "/video", "/show", "/torrent"):
        return 403, {"ok": False}
    try:
        if path == "/show":
            item = {"kind": "show"}
        else:
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError("esperado um objeto JSON")
            item = _video_item(data) if path == "/video" else \
                _torrent_item(data, local=origin == "") if path == "/torrent" else _download_item(data)
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        return 400, {"ok": False, "error": str(exc)[:200]}
    item["extension_ok"] = extension_ok(headers)  # lets the app suggest an update
    item["extension_version"] = str(headers.get("x-flowdl-ext", ""))[:20]
    on_add(item)
    return 200, {"ok": True, **({"rid": item["rid"]} if "rid" in item else {})}


class BrowserBridge:
    def __init__(self, on_add: Callable[[dict], None], port: int = DEFAULT_PORT, api=None, on_stream=None,
                 key: str | None = None, on_outdated: Callable[[], None] | None = None):
        self.key = key or bridge_key()
        self.on_outdated = on_outdated
        self.on_add = on_add
        self.api = api              # request status / control / browser finished
        self.on_stream = on_stream  # sends a download's bytes to the browser
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: never share the port
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # POSIX: allow re-binding right after a restart while old connections are in
            # TIME_WAIT (it does not let two programs listen on the port at the same time).
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind(("127.0.0.1", port))
            self.sock.listen(16)
        except OSError:
            self.sock.close()
            raise
        self.port = self.sock.getsockname()[1]
        self._running = False
        self._clients = 0  # requests being answered right now
        self._clients_cond = threading.Condition()
        self._thread = threading.Thread(target=self._serve, name="bridge", daemon=True)

    def start(self) -> "BrowserBridge":
        self._running = True
        self._thread.start()
        return self

    def stop(self) -> None:
        self._running = False
        try:  # wake the blocked accept() so the thread can exit
            socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
        except OSError:
            pass
        self._thread.join(2)
        self.sock.close()
        with self._clients_cond:  # let requests already received finish (their events count)
            self._clients_cond.wait_for(lambda: self._clients == 0, timeout=3)

    def _serve(self) -> None:
        while self._running:
            try:
                conn, _addr = self.sock.accept()  # sleeps here: no CPU while idle
            except OSError:
                return
            if not self._running:
                conn.close()
                return
            threading.Thread(target=self._client_counted, args=(conn,), daemon=True).start()

    def _client_counted(self, conn: socket.socket) -> None:
        with self._clients_cond:
            self._clients += 1
        try:
            self._client(conn)
        finally:
            with self._clients_cond:
                self._clients -= 1
                self._clients_cond.notify_all()

    def _client(self, conn: socket.socket) -> None:
        cors = ""
        try:
            conn.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk or len(data) > MAX_HEADER:
                    conn.close()
                    return
                data += chunk
            head, body = data.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").split("\r\n")
            method, path, _version = lines[0].split(" ", 2)
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            origin = headers.get("origin", "")
            if origin and origin_allowed(origin):
                # Only the extension (chrome-extension://...) is answered with these, never a
                # web page. Browsers may check before a POST to this computer (a "preflight",
                # including the private / local network check) and need to see them.
                cors = (f"Access-Control-Allow-Origin: {origin}\r\nVary: Origin\r\n" if origin else "")
            else:
                cors = ""
            if method == "OPTIONS":
                allowed = bool(cors)
                conn.sendall((f"HTTP/1.1 {204 if allowed else 403} {'No Content' if allowed else 'Forbidden'}\r\n"
                              + (cors + "Access-Control-Allow-Methods: GET, POST\r\n"
                                 "Access-Control-Allow-Headers: Content-Type, X-FlowDL, X-FlowDL-Ext, X-FlowDL-Key, X-FlowDL-Nonce\r\n"
                                 "Access-Control-Allow-Private-Network: true\r\n"
                                 "Access-Control-Allow-Local-Network: true\r\n"
                                 "Access-Control-Max-Age: 600\r\n" if allowed else "")
                              + "Content-Length: 0\r\nConnection: close\r\n\r\n").encode())
                conn.close()
                return
            if method == "GET" and path.startswith(("/stream/", "/play/")) and self.on_stream:
                # The token in the address is the key (the browser can't send our header).
                self.on_stream(conn, path.split("?")[0], headers)  # closes the connection
                return
            length = min(int(headers.get("content-length") or 0), MAX_BODY)
            while len(body) < length:
                chunk = conn.recv(min(65536, length - len(body)))
                if not chunk:
                    break
                body += chunk
            code, payload = handle_request(method, path.split("?")[0], headers, body[:length],
                                           self.on_add, self.api, self.key, self.on_outdated)
        except (OSError, ValueError):
            code, payload = 400, {"ok": False}
        except Exception as exc:  # never leave the browser waiting with no answer
            import traceback
            traceback.print_exc()
            code, payload = 500, {"ok": False, "error": type(exc).__name__}
        try:
            out = json.dumps(payload).encode()
            conn.sendall(f"HTTP/1.1 {code} {REASONS.get(code, '')}\r\nContent-Type: application/json\r\n{cors}"
                         f"Content-Length: {len(out)}\r\nConnection: close\r\n\r\n".encode() + out)
        except OSError:
            pass
        finally:
            conn.close()
