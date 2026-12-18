"""Torrents (magnet links and .torrent files), with libtorrent.

libtorrent (the library qBittorrent and Deluge use; BSD licence) is not part of the app: it is
installed on request (Settings → Atualizações → Torrents), like ffmpeg - a 5 MB download from
the Python Package Index, checked against the SHA-256 written below, through the app's proxy.
Only its one module file is kept, in the app's own folder.

A torrent download has the same interface as engine.DownloadTask (list, details, pause /
resume, saved list). What libtorrent needs to resume (the torrent itself, which pieces are
done) is kept in the app's folder (``state_dir``), not in the list file.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import sys
import threading
import time
import uuid
import warnings

from .engine import format_size, sanitize_filename
from .limiter import GLOBAL_LIMITER
from .status import Status

LT_VERSION = "2.1.3"
# The exact files the app accepts (anything else is refused): platform -> (url, sha256, size).
WHEELS = {
    ("win32", 64, (3, 12)): (
        "https://files.pythonhosted.org/packages/65/fc/67376d03365c9b9ff62872dd4c73714ad78d28091675f45a6c31cf9a3fe0/"
        "libtorrent-2.1.3-cp312-cp312-win_amd64.whl",
        "9cb8cbf4dc96b9570908d3db606bd2d50cd951b9568e7b7c0fb95e13734929e9", 5002426),
    ("linux", 64, (3, 12)): (
        "https://files.pythonhosted.org/packages/7a/e0/1bd6a396c2aabd7e46b0178f796677aa1063dab20427dc4c384e94268a9a/"
        "libtorrent-2.1.3-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
        "ab98faefe0d2be0517767264099dec2baeee3814e2c87fa81bc9da510f0a7fc7", 8312623),
}
MAX_TORRENT_FILE = 20 * 1024 * 1024  # (a .torrent of a huge torrent is a few MB at most)
MAGNET = re.compile(r"^magnet:\?\S*xt=urn:bt(ih|mh):", re.I)
WORK_ROUNDS = 0.5   # status refresh while downloading (s)
RESUME_EVERY = 30   # what is done is saved this often (s): a crash loses little

# Settings of the shared session that tests replace (no DHT / router discovery on a test machine)
SESSION_OVERRIDES: dict = {}
EXTRA_PEERS: list = []  # (tests: peers to connect to directly, (host, port))


def is_magnet(text: str) -> bool:
    return bool(MAGNET.match((text or "").strip()))


def looks_like_torrent(text: str) -> bool:
    """A magnet link, a .torrent link or a .torrent file on this computer."""
    t = (text or "").strip()
    if is_magnet(t):
        return True
    low = t.lower().split("?")[0].split("#")[0]
    return low.endswith(".torrent") and (low.startswith(("http://", "https://")) or os.path.isfile(t))


# ------------------------------------------------------------------ the library
def _wheel():
    return WHEELS.get(("win32" if os.name == "nt" else sys.platform, 64 if sys.maxsize > 2**32 else 32,
                       sys.version_info[:2]))


def lib_home():
    from .paths import config_dir
    return config_dir() / f"libtorrent-{LT_VERSION}"


_lt = None
_lt_lock = threading.Lock()


def _own_copy() -> str | None:
    """The module file of the app's own copy, if installed."""
    folder = lib_home() / "libtorrent"
    try:
        names = [n for n in os.listdir(folder) if re.fullmatch(r"__init__\.[\w.-]+\.(pyd|so)", n)]
    except OSError:
        return None
    return str(folder / names[0]) if names else None


def _load_own():
    """Load the app's own copy by its exact path (never another libtorrent by mistake)."""
    import importlib.util
    path = _own_copy()
    if path is None:
        raise ImportError("not installed")
    if os.name == "nt":
        # The module needs the Microsoft C++ runtime: the app carries it next to itself.
        for d in {getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)}:
            if d and os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except OSError:
                    pass
    spec = importlib.util.spec_from_file_location("libtorrent", path,
                                                  submodule_search_locations=[os.path.dirname(path)])
    if spec is None or spec.loader is None:
        raise ImportError("not a module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules.setdefault("libtorrent", module)
    return module


def load():
    """The libtorrent module (the app's own copy if installed, else one installed in Python),
    or None."""
    global _lt
    with _lt_lock:
        if _lt is not None:
            return _lt
        try:
            _lt = _load_own() if _own_copy() else __import__("libtorrent")
        except Exception:  # (ImportError, or a damaged file: OSError on Windows)
            return None
        return _lt


def available() -> bool:
    return load() is not None


def state() -> str:
    if _own_copy():
        return "instalado pela app"
    try:
        import importlib.util
        return "encontrado no sistema" if importlib.util.find_spec("libtorrent") else "não instalado"
    except (ImportError, ValueError):
        return "não instalado"


def can_install() -> bool:
    return _wheel() is not None


def install(progress=None, wheel=None) -> tuple[bool, str]:
    """Download libtorrent into the app's folder. ``progress(done, total)`` while downloading.
    Returns (ok, message). Nothing is kept unless the checksum matches. (``wheel``: tests.)"""
    import http.client
    import zipfile
    from . import net
    spec = wheel or _wheel()
    if spec is None:
        return False, "não há uma versão do suporte a torrents para este sistema"
    url, want, size = spec
    home = lib_home()
    home.mkdir(parents=True, exist_ok=True)
    tmp = home / "download.tmp"
    digest = hashlib.sha256()
    done = [0]
    try:
        with open(tmp, "wb") as out:
            def piece(chunk: bytes) -> None:
                done[0] += len(chunk)
                digest.update(chunk)
                out.write(chunk)
                if progress:
                    progress(done[0], size)
            try:
                net.fetch(url, size + 1024, timeout=60, on_chunk=piece)
            except ValueError:
                return False, "o ficheiro é maior do que o esperado: não foi instalado"
            except (OSError, http.client.HTTPException) as exc:
                return False, f"o download falhou ({exc})"
        if digest.hexdigest() != want:
            return False, "o ficheiro descarregado não confere com o checksum: não foi instalado"
        try:
            with zipfile.ZipFile(tmp) as z:
                # Only the module itself, by exact place (libtorrent/__init__.<platform>.pyd|so).
                member = next((i for i in z.infolist()
                               if re.fullmatch(r"libtorrent/__init__\.[\w.-]+\.(pyd|so)", i.filename)), None)
                if member is None:
                    return False, "o ficheiro não é o esperado: não foi instalado"
                folder = home / "libtorrent"
                folder.mkdir(exist_ok=True)
                name = member.filename.split("/")[1]
                part = folder / (name + ".part")
                with z.open(member) as src, open(part, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                part.replace(folder / name)
        except (zipfile.BadZipFile, OSError) as exc:
            return False, f"não consegui extrair ({exc})"
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    global _lt
    try:
        lt = _load_own()  # (proves that this very file works on this computer)
    except Exception:
        shutil.rmtree(lib_home(), ignore_errors=True)
        return False, "o suporte a torrents descarregado não arrancou: foi removido"
    with _lt_lock:
        _lt = _lt or lt
    return True, f"suporte a torrents instalado (libtorrent {lt.__version__})"


def remove() -> bool:
    """Remove the app's copy. False if it is in use (it goes when the app restarts)."""
    if _lt is not None and _own_copy():
        return False
    shutil.rmtree(lib_home(), ignore_errors=True)
    return True


# ------------------------------------------------------------------ Windows: magnet links, .torrent files
PROG_ID = "FlowDownloads.Torrent"


def open_command() -> str:
    """How Windows starts us for a magnet link or a .torrent file ("%1" is the link / file)."""
    import subprocess
    from .paths import background_command
    return subprocess.list2cmdline([c for c in background_command() if c != "--background"] + ["--open"]) \
        + ' "%1"'


def register_links(on: bool) -> bool:
    """Make (or stop making) Flow Downloads open magnet links and .torrent files - for this
    user only, no administrator. Turning it off only removes what points to us."""
    if os.name != "nt":
        return False
    import winreg
    from .paths import FROZEN
    hk, classes = winreg.HKEY_CURRENT_USER, r"Software\Classes"
    command = open_command()
    icon = f'"{sys.executable}",0' if FROZEN else ""

    def put(path: str, values: dict) -> None:
        with winreg.CreateKey(hk, classes + "\\" + path) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def get(path: str, name: str = "") -> str | None:
        try:
            with winreg.OpenKey(hk, classes + "\\" + path) as key:
                return str(winreg.QueryValueEx(key, name)[0])
        except OSError:
            return None

    def drop_tree(path: str) -> None:
        try:
            with winreg.OpenKey(hk, classes + "\\" + path) as key:
                children = []
                i = 0
                while True:
                    try:
                        children.append(winreg.EnumKey(key, i))
                    except OSError:
                        break
                    i += 1
            for child in children:
                drop_tree(path + "\\" + child)
            winreg.DeleteKey(hk, classes + "\\" + path)
        except OSError:
            pass

    try:
        if on:
            put("magnet", {"": "URL:Magnet link", "URL Protocol": ""})
            put(r"magnet\shell\open\command", {"": command})
            put(PROG_ID, {"": "Torrent (Flow Downloads)"})
            put(PROG_ID + r"\shell\open\command", {"": command})
            if icon:
                put(r"magnet\DefaultIcon", {"": icon})
                put(PROG_ID + r"\DefaultIcon", {"": icon})
            put(".torrent", {"": PROG_ID})
            put(r".torrent\OpenWithProgids", {PROG_ID: ""})
        else:
            mine = (get(r"magnet\shell\open\command") or "").lower()
            if mine == command.lower() or ("flow downloads" in mine and "--open" in mine):
                drop_tree("magnet")
            if get(".torrent") == PROG_ID:
                with winreg.OpenKey(hk, classes + r"\.torrent", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, "")
            try:
                with winreg.OpenKey(hk, classes + r"\.torrent\OpenWithProgids", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, PROG_ID)
            except OSError:
                pass
            drop_tree(PROG_ID)
    except OSError:
        return False
    try:  # Explorer picks the change up now (not at the next sign-in)
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass
    return True


# ------------------------------------------------------------------ the shared session
class _Session:
    """One libtorrent session for all torrents (one listening port, one DHT)."""

    def __init__(self, lt) -> None:
        self.lt = lt
        from . import __version__
        pack = {
            "user_agent": f"FlowDownloads/{__version__} libtorrent/{lt.__version__}",
            "listen_interfaces": "0.0.0.0:6881,[::]:6881",
            "alert_mask": int(lt.alert.category_t.error_notification | lt.alert.category_t.storage_notification
                              | lt.alert.category_t.status_notification),
            "enable_dht": True, "enable_lsd": True, "enable_upnp": True, "enable_natpmp": True,
            "dht_bootstrap_nodes": "dht.libtorrent.org:25401,router.bittorrent.com:6881,"
                                   "router.utorrent.com:6881,dht.transmissionbt.com:6881",
        }
        pack.update(SESSION_OVERRIDES)
        self.ses = lt.session(pack)
        self.tasks: dict[str, "TorrentTask"] = {}  # info-hash -> task
        self.lock = threading.Lock()
        self._applied = None
        self.apply()
        threading.Thread(target=self._alerts, name="torrent-alerts", daemon=True).start()

    @staticmethod
    def key(handle) -> str:
        try:
            return str(handle.info_hashes().get_best())
        except Exception:  # (an invalid handle)
            return ""

    def apply(self) -> None:
        """Speed limits and proxy, as the app's settings say now (cheap: only when changed)."""
        from . import proxy
        rate = int(GLOBAL_LIMITER.rate or 0)
        p = proxy.current()
        want = (rate, p.get("mode"), p.get("host"), p.get("port"), p.get("user"), p.get("password"))
        if want == self._applied:
            return
        self._applied = want
        types = self.lt.proxy_type_t
        pack = {"download_rate_limit": rate,
                # (the slow modes are for playing or watching meanwhile: sending also hurts)
                "upload_rate_limit": rate}
        mode, host, port = p.get("mode"), p.get("host"), p.get("port")
        if mode in ("http", "socks5") and host and port:
            auth = bool(p.get("user"))
            kind = (types.socks5_pw if auth else types.socks5) if mode == "socks5" else \
                (types.http_pw if auth else types.http)
            pack.update(proxy_type=int(kind), proxy_hostname=host, proxy_port=int(port),
                        proxy_username=p.get("user") or "", proxy_password=p.get("password") or "",
                        proxy_hostnames=True, proxy_peer_connections=True, proxy_tracker_connections=True)
        else:
            pack.update(proxy_type=int(types.none))
        self.ses.apply_settings(pack)

    def _alerts(self) -> None:
        lt = self.lt
        while True:
            try:
                self.ses.wait_for_alert(1000)
                alerts = self.ses.pop_alerts()
            except Exception:
                time.sleep(1)
                continue
            for a in alerts:
                handle = getattr(a, "handle", None)
                with self.lock:
                    task = self.tasks.get(self.key(handle)) if handle is not None else None
                if task is None:
                    continue
                try:
                    if isinstance(a, lt.save_resume_data_alert):
                        task._resume_saved(lt.write_resume_data_buf(a.params))
                    elif isinstance(a, lt.save_resume_data_failed_alert):
                        task._resume_saved(None)
                    elif isinstance(a, lt.metadata_received_alert):
                        task._metadata = True
                    elif isinstance(a, (lt.file_error_alert, lt.torrent_error_alert)):
                        task._failure = _plain_error(a)
                except Exception:
                    pass


def _plain_error(alert) -> str:
    text = str(getattr(alert, "message", lambda: "")() or "")
    low = text.lower()
    if "no space" in low or "disk full" in low or "not enough space" in low:
        return "disco cheio: liberte espaço e continue o download"
    if "denied" in low or "permission" in low:
        return "sem permissão para escrever na pasta de destino"
    return text[:160] or "erro do torrent"


_session: _Session | None = None


def session() -> _Session:
    global _session
    with _lt_lock:
        if _session is not None:
            return _session
    lt = load()
    if lt is None:
        raise RuntimeError("o suporte a torrents não está instalado (Configurações → Atualizações)")
    with _lt_lock:
        if _session is None:
            _session = _Session(lt)
        return _session


# ------------------------------------------------------------------ reading a torrent
def _files_of(ti) -> list[dict]:
    """[{index, path, size}] without the padding files libtorrent adds between real files."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        fs = ti.files()
        pad = getattr(fs, "flag_pad_file", 1)
        return [{"index": i, "path": fs.file_path(i).replace("\\", "/"), "size": fs.file_size(i)}
                for i in range(fs.num_files()) if not fs.file_flags(i) & pad]


def info_from_params(params: bytes) -> dict:
    """What the add dialog shows: {name, size, files, magnet, params} from resume-format bytes."""
    lt = load()
    atp = lt.read_resume_data(params)
    ti = atp.ti
    if ti is None:
        raise ValueError("o torrent não tem a lista de ficheiros")
    files = _files_of(ti)
    return {"name": ti.name(), "size": sum(f["size"] for f in files), "files": files,
            "magnet": lt.make_magnet_uri(ti), "params": params}


def read_torrent_file(data: bytes) -> dict:
    """A .torrent file's content -> info (see info_from_params). ValueError if it is not one."""
    lt = load()
    if lt is None:
        raise RuntimeError("o suporte a torrents não está instalado")
    if not data or len(data) > MAX_TORRENT_FILE or not data.startswith(b"d"):
        raise ValueError("não é um ficheiro .torrent")
    try:
        ti = lt.torrent_info(lt.bdecode(data))
    except Exception as exc:
        raise ValueError(f"ficheiro .torrent inválido ({exc})") from None
    atp = lt.add_torrent_params()
    atp.ti = ti
    return info_from_params(lt.write_resume_data_buf(atp))


def fetch_metadata(magnet: str, stop: threading.Event | None = None, timeout: float = 600,
                   peers: list | None = None) -> dict:
    """Ask the swarm for a magnet link's file list (nothing is downloaded yet). Returns the
    info (see info_from_params). Raises TimeoutError / InterruptedError / ValueError."""
    lt = load()
    s = session()
    try:
        atp = lt.parse_magnet_uri(magnet.strip())
    except Exception:
        raise ValueError("link magnet inválido") from None
    from .paths import config_dir
    atp.save_path = str(config_dir() / "torrents" / "lista")
    atp.flags = (atp.flags | lt.torrent_flags.default_dont_download | lt.torrent_flags.upload_mode) \
        & ~lt.torrent_flags.auto_managed & ~lt.torrent_flags.paused
    probe = _Probe()
    h = s.ses.add_torrent(atp)
    key = _Session.key(h)
    with s.lock:
        busy = s.tasks.get(key)
        if busy is None:
            s.tasks[key] = probe
    if busy is not None:  # already in the list (downloading): its info is known
        raise ValueError("este torrent já está na lista de downloads")
    try:
        for p in (peers or []) + EXTRA_PEERS:
            h.connect_peer(p)
        end = time.monotonic() + timeout
        while not h.status().has_metadata:
            if stop is not None and stop.is_set():
                raise InterruptedError
            if time.monotonic() > end:
                raise TimeoutError("ninguém respondeu com a lista de ficheiros deste torrent")
            time.sleep(0.2)
        h.save_resume_data(lt.save_resume_flags_t.save_info_dict)
        if not probe.done.wait(20) or not probe.data:
            raise TimeoutError("não consegui ler a lista de ficheiros")
        return info_from_params(probe.data)
    finally:
        with s.lock:
            if s.tasks.get(key) is probe:
                del s.tasks[key]
        try:
            s.ses.remove_torrent(h)
        except Exception:
            pass


class _Probe:
    """Stands for a task while the add dialog asks the swarm for a magnet's file list."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.data = None
        self._metadata = False
        self._failure = None

    def _resume_saved(self, data) -> None:
        self.data = data
        self.done.set()


# ------------------------------------------------------------------ the download
class TorrentTask:
    """Same interface as engine.DownloadTask (list, details, pause / resume, saved list)."""

    kind = "torrent"

    def __init__(self, dest_dir: str, params: bytes, wanted: list[int] | None = None,
                 name: str | None = None, magnet: str = "", task_id: str | None = None,
                 speed_limit: int = 0, size: int | None = None):
        from .limiter import RateLimiter
        self.id = task_id or "t" + uuid.uuid4().hex[:15]
        self.url = magnet or "magnet:"
        self.dest_dir = dest_dir
        self.wanted = list(wanted) if wanted is not None else None  # file indexes (None: all)
        self.filename = sanitize_filename(name or "torrent")
        self.path = os.path.join(dest_dir, self.filename)
        self.size = size
        self.downloaded = 0
        self.uploaded = 0
        self.speed = 0.0
        self.upload_speed = 0.0
        self.peers = 0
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
        self.connections = 0  # (libtorrent decides how many peers)
        self.state_dir: str | None = None  # set by the manager (the app's folder)
        self._params = params              # until the first save (then: the file in state_dir)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._resume_event = threading.Event()
        self._resume_data = None
        self._metadata = False
        self._failure: str | None = None
        self.on_done = None
        self.on_change = None

    # -- the interface the list and the details use
    @property
    def progress(self) -> float:
        if self.status == Status.COMPLETED:
            return 1.0
        return min(1.0, self.downloaded / self.size) if self.size else 0.0

    @property
    def eta(self) -> float | None:
        if not self.size or self.speed <= 0:
            return None
        return max(0, self.size - self.downloaded) / self.speed

    @property
    def active_connections(self) -> int:
        return self.peers

    @property
    def category(self) -> str:
        return "Torrents"

    @property
    def speed_limit(self) -> int:
        return int(self.limiter.rate)

    @speed_limit.setter
    def speed_limit(self, value: int) -> None:
        self.limiter.rate = max(0, int(value))

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running() and self._stop.is_set():
            self._thread.join(15)
        if self.is_running() or self.status == Status.COMPLETED:
            return
        self._stop.clear()
        self.error = None
        self.status = Status.CONNECTING
        self._thread = threading.Thread(target=self._run, name=f"torrent-{self.id}", daemon=True)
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
        return (f"Torrent {self.filename}  estado: {self.status}" + (f"  erro: {self.error}" if self.error else "")
                + f"\nparceiros: {self.peers}  recebido: {format_size(self.downloaded)}"
                + f"  enviado: {format_size(self.uploaded)}")

    def files_to_remove(self) -> list[str]:
        """What "delete with the files" removes: the torrent's own files (never the folder)."""
        out = []
        try:
            info = info_from_params(self._load_params())
        except Exception:
            return [self.path] if os.path.isfile(self.path) else []
        wanted = None if self.wanted is None else set(self.wanted)
        root = os.path.realpath(self.dest_dir)
        for f in info["files"]:
            if wanted is None or f["index"] in wanted:
                parts = [p for p in f["path"].split("/") if p not in ("", ".", "..")]
                path = os.path.join(self.dest_dir, *parts)
                # Names come from whoever made the torrent: never anything outside its folder
                # (a link or a crafted name pointing elsewhere is left alone).
                try:
                    inside = os.path.commonpath([root, os.path.realpath(path)]) == root
                except ValueError:  # (another drive)
                    inside = False
                if parts and inside:
                    out.append(path)
        return out

    # -- saving
    def _state_file(self) -> str | None:
        return os.path.join(self.state_dir, f"{self.id}.resume") if self.state_dir else None

    def _load_params(self) -> bytes:
        path = self._state_file()
        if path and os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
        if self._params:
            return self._params
        raise FileNotFoundError("os dados deste torrent perderam-se: adicione-o de novo")

    def _store(self, data: bytes) -> None:
        path = self._state_file()
        if not path or not data:
            self._params = data or self._params
            return
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
            self._params = None  # (on disk now: not kept in memory)
        except OSError:
            self._params = data

    def forget(self) -> None:
        """Removed from the list: its resume data goes too."""
        path = self._state_file()
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def to_dict(self) -> dict:
        if self.state_dir and self._params:
            self._store(self._params)
        d = {"kind": self.kind, "id": self.id, "url": self.url, "dest_dir": self.dest_dir,
             "filename": self.filename, "path": self.path, "size": self.size, "wanted": self.wanted,
             "downloaded": self.downloaded, "status": self.status, "added_at": self.added_at,
             "speed_limit": self.speed_limit, "check": self.check}
        if self._params:  # (no folder to keep it in: inline)
            d["params"] = base64.b64encode(self._params).decode("ascii")
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "TorrentTask":
        if not isinstance(d.get("dest_dir"), str) or not isinstance(d.get("id"), str):
            raise ValueError("damaged torrent entry")
        params = base64.b64decode(d["params"]) if isinstance(d.get("params"), str) else b""
        wanted = d.get("wanted")
        wanted = [int(i) for i in wanted if isinstance(i, int)] if isinstance(wanted, list) else None
        t = cls(d["dest_dir"], params, wanted, d.get("filename"), str(d.get("url") or ""), d["id"],
                d.get("speed_limit", 0) if isinstance(d.get("speed_limit"), int) else 0,
                d.get("size") if isinstance(d.get("size"), int) else None)
        t.path = d.get("path") if isinstance(d.get("path"), str) else t.path
        t.downloaded = d.get("downloaded", 0) if isinstance(d.get("downloaded"), int) else 0
        t.added_at = d.get("added_at", t.added_at)
        t.check = d.get("check", "") if isinstance(d.get("check"), str) else ""
        status = d.get("status")
        t.after_ran = status == Status.COMPLETED
        t.status = status if status in (Status.COMPLETED, Status.ERROR) else Status.PAUSED
        return t

    # -- called from the session's alert thread
    def _resume_saved(self, data) -> None:
        if data:
            self._store(data)
        self._resume_event.set()

    def _save_resume(self, h, wait: float, flush: bool = False) -> None:
        """``flush``: libtorrent first writes everything it still holds to the files (at the
        end and on pause: before, the last pieces could still be in its write queue)."""
        lt = load()
        flags = lt.save_resume_flags_t.save_info_dict
        if flush:
            flags |= lt.save_resume_flags_t.flush_disk_cache
        self._resume_event.clear()
        try:
            h.save_resume_data(flags)
        except Exception:
            return
        self._resume_event.wait(wait)

    @staticmethod
    def _close(s: "_Session", h, task) -> None:
        """Take the torrent out of the session and wait until it let go of its files (Windows
        keeps files of a torrent still in the session open: "Abrir", extract, antivirus)."""
        with s.lock:
            key = _Session.key(h)
            if s.tasks.get(key) is task:
                del s.tasks[key]
        try:
            s.ses.remove_torrent(h)  # (the files stay: nothing is shared after it ends)
        except Exception:
            return
        end = time.monotonic() + 15
        while time.monotonic() < end:
            try:
                if not h.is_valid():
                    break
            except Exception:
                break
            time.sleep(0.05)

    # -- the work
    def _changed(self) -> None:
        if self.on_change:
            try:
                self.on_change(self)
            except Exception:
                pass

    def _run(self) -> None:
        h = None
        s = None
        try:
            s = session()
            lt = s.lt
            atp = lt.read_resume_data(self._load_params())
            atp.save_path = self.dest_dir
            atp.flags = (atp.flags & ~lt.torrent_flags.auto_managed & ~lt.torrent_flags.paused
                         & ~lt.torrent_flags.upload_mode & ~lt.torrent_flags.default_dont_download)
            if atp.ti is not None:
                atp.piece_priorities = []  # (the magnet's list-only probe left them all at "skip")
                n = atp.ti.num_files()
                if self.wanted is not None:
                    keep = set(self.wanted)
                    atp.file_priorities = [4 if i in keep else 0 for i in range(n)]
                else:
                    atp.file_priorities = [4] * n
            os.makedirs(self.dest_dir, exist_ok=True)
            h = s.ses.add_torrent(atp)
            key = _Session.key(h)
            with s.lock:
                if key in s.tasks and s.tasks[key] is not self:
                    s.ses.remove_torrent(h)
                    h = None
                    raise ValueError("este torrent já está a ser baixado noutra linha da lista")
                s.tasks[key] = self
            for p in EXTRA_PEERS:
                h.connect_peer(p)
            if self.speed_limit:
                h.set_download_limit(self.speed_limit)
            last_save = time.monotonic()
            limit_now = self.speed_limit
            while not self._stop.is_set():
                s.apply()
                if self.speed_limit != limit_now:
                    limit_now = self.speed_limit
                    h.set_download_limit(limit_now or -1)
                st = h.status()
                states = st.states
                if st.has_metadata:
                    self.size = st.total_wanted
                    if st.name and sanitize_filename(st.name) != self.filename:
                        self.filename = sanitize_filename(st.name)
                        self.path = os.path.join(self.dest_dir, self.filename)
                self.downloaded = st.total_wanted_done
                self.uploaded = st.all_time_upload
                self.speed = float(st.download_payload_rate)
                self.upload_speed = float(st.upload_payload_rate)
                self.peers = st.num_peers
                if self._failure:
                    raise RuntimeError(self._failure)
                if st.errc.value():
                    raise RuntimeError(st.errc.message() or "erro do torrent")
                if st.state == states.downloading_metadata:
                    self.status, self.connection_note = Status.CONNECTING, "a obter a lista de ficheiros"
                elif st.state in (states.checking_files, states.checking_resume_data, states.queued_for_checking):
                    self.status, self.connection_note = Status.CONNECTING, "a verificar o que já existe"
                elif st.is_finished and st.has_metadata and st.total_wanted_done >= st.total_wanted:
                    break  # (every chosen byte is here and checked)
                else:
                    self.status = Status.DOWNLOADING
                    self.connection_note = "" if self.peers else "à procura de parceiros"
                if self._metadata:
                    self._metadata = False
                    self._save_resume(h, 10)  # (keep the file list: a magnet needs no swarm again)
                if time.monotonic() - last_save > RESUME_EVERY:
                    last_save = time.monotonic()
                    self._save_resume(h, 10)
                self._changed()
                self._stop.wait(WORK_ROUNDS)
            self._save_resume(h, 30, flush=True)
            closing, h = h, None
            self._close(s, closing, self)
            if self._stop.is_set():
                self.status = Status.PAUSED
            else:
                self.downloaded = self.size or self.downloaded
                self.speed = 0.0
                if self.mark_internet:  # (Windows warns before opening a program from a torrent too)
                    from .system import mark_from_internet
                    for path in self.files_to_remove():
                        mark_from_internet(path, "about:internet")
                self.status = Status.COMPLETED
        except Exception as exc:  # (FileNotFoundError, RuntimeError, ValueError, libtorrent's own)
            self.error = str(exc)[:200] or "erro do torrent"
            self.status = Status.ERROR
        finally:
            self.speed = self.upload_speed = 0.0
            self.peers = 0
            self.connection_note = ""
            if h is not None and s is not None:  # (stopped by an error)
                self._close(s, h, self)
            self._changed()
            if self.status in (Status.COMPLETED, Status.ERROR, Status.PAUSED) and self.on_done:
                try:
                    self.on_done(self)
                except Exception:
                    pass
