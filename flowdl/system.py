"""Small things the operating system does for us (kept tiny: imported only when needed).

- keep the computer awake while downloads run (Windows sleeps on its own otherwise);
- mark finished files as "came from the internet" so Windows still warns before running them,
  exactly as for a file saved by the browser;
- plain-language messages for disk problems.
"""

from __future__ import annotations

import errno
import os
import threading
import time
import urllib.parse

# ------------------------------------------------------------------ keep awake
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class Awake:
    """While ``busy()`` is true, ask Windows not to go to sleep. The request belongs to the
    thread that made it, so one small thread holds it and ends when the downloads end."""

    def __init__(self, busy) -> None:
        self.busy = busy
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def poke(self) -> None:
        if os.name != "nt":
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._hold, name="awake", daemon=True)
            self._thread.start()

    def _hold(self) -> None:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        try:
            while self.busy():
                time.sleep(3)
        finally:
            kernel32.SetThreadExecutionState(ES_CONTINUOUS)  # sleep is allowed again


# ------------------------------------------------------------- mark of the web
def zone_identifier(url: str, referrer: str | None = None) -> str:
    """The text Windows keeps next to a downloaded file (the "Mark of the Web"): zone 3 =
    Internet. Addresses go without any user:password part."""
    def clean(u: str | None) -> str | None:
        if not u:
            return None
        p = urllib.parse.urlsplit(u)
        if p.scheme not in ("http", "https", "ftp"):
            return None
        host = p.hostname or ""
        if p.port:
            host += f":{p.port}"
        return urllib.parse.urlunsplit((p.scheme, host, p.path, p.query, ""))
    lines = ["[ZoneTransfer]", "ZoneId=3"]
    if clean(referrer):
        lines.append("ReferrerUrl=" + clean(referrer))
    if clean(url):
        lines.append("HostUrl=" + clean(url))
    return "\r\n".join(lines) + "\r\n"


def mark_from_internet(path: str, url: str, referrer: str | None = None) -> bool:
    """Windows only (NTFS keeps it in a hidden stream of the file; other disks just skip it)."""
    if os.name != "nt":
        return False
    try:
        with open(path + ":Zone.Identifier", "w", encoding="ascii", errors="replace") as f:
            f.write(zone_identifier(url, referrer))
        return True
    except OSError:
        return False  # FAT32 / exFAT pen drives have no place for it


# --------------------------------------------------------------- sparse files
FILE_ATTRIBUTE_SPARSE_FILE = 0x200


def make_sparse(f) -> bool:
    """Windows (NTFS): mark an open file as sparse. Other systems already work this way."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                             wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                             wintypes.LPVOID]
        kernel32.DeviceIoControl.restype = wintypes.BOOL
        returned = wintypes.DWORD(0)
        handle = msvcrt.get_osfhandle(f.fileno())
        return bool(kernel32.DeviceIoControl(handle, 0x900C4, None, 0, None, 0,  # FSCTL_SET_SPARSE
                                             ctypes.byref(returned), None))
    except (OSError, AttributeError, ValueError):
        return False  # FAT32 / exFAT drives: a normal file, as before


# ------------------------------------------------------------- disk problems
DISK_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}
NO_PERMISSION = {errno.EACCES, errno.EPERM, errno.EROFS}


def disk_message(exc: OSError, folder: str) -> str:
    """What went wrong with the disk, said plainly, with what to do."""
    winerror = getattr(exc, "winerror", None)
    if exc.errno in DISK_FULL or winerror in (39, 112):
        return f"Disco cheio em {folder}: liberte espaço e clique em Retomar"
    if exc.errno in NO_PERMISSION or winerror in (5, 19):
        return f"Sem permissão para gravar em {folder}: escolha outra pasta"
    if exc.errno == errno.ENOENT or winerror in (2, 3):
        return f"A pasta {folder} já não existe (disco removido?): ligue-o ou escolha outra pasta"
    return f"Erro ao gravar em {folder}: {exc.strerror or exc}"


def free_space(folder: str) -> int | None:
    import shutil
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


# Taskbar button progress (Windows 7+): ITaskbarList3, through ctypes (no extra package).
TBPF_NOPROGRESS, TBPF_INDETERMINATE, TBPF_NORMAL, TBPF_ERROR, TBPF_PAUSED = 0, 1, 2, 4, 8


class TaskbarProgress:
    """The green (or red) bar under the app's button on the Windows taskbar, as Explorer shows
    while copying. Does nothing elsewhere, or if Windows refuses: it is only a nicety."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self._ptr = None
        self._last = None
        if os.name != "nt" or not hwnd:
            return
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                            ("d", ctypes.c_ubyte * 8)]

            def guid(text: str) -> GUID:
                g = GUID()
                ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
                return g

            ole32 = ctypes.oledll.ole32
            try:
                ole32.CoInitialize(None)  # (Tk's thread: usually already done - that is fine)
            except OSError:
                pass
            ptr = ctypes.c_void_p()
            ole32.CoCreateInstance(ctypes.byref(guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")), None, 1,
                                   ctypes.byref(guid("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")),
                                   ctypes.byref(ptr))
            vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                               ctypes.POINTER(ctypes.c_void_p))
            proto = ctypes.WINFUNCTYPE
            self._init = proto(ctypes.HRESULT, ctypes.c_void_p)(vtbl[3])
            self._value = proto(ctypes.HRESULT, ctypes.c_void_p, wintypes.HWND, ctypes.c_ulonglong,
                                ctypes.c_ulonglong)(vtbl[9])
            self._state = proto(ctypes.HRESULT, ctypes.c_void_p, wintypes.HWND, ctypes.c_int)(vtbl[10])
            self._release = proto(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
            self._init(ptr)
            self._ptr = ptr
        except (OSError, AttributeError, ValueError):
            self._ptr = None

    def show(self, state: int, done: int = 0, total: int = 0) -> None:
        """``state``: TBPF_*; with a total, the bar is ``done`` of ``total``."""
        key = (state, round(1000 * done / total) if total else 0)
        if self._ptr is None or key == self._last:
            return  # (only a change goes to Windows: this runs at every redraw)
        self._last = key
        try:
            self._state(self._ptr, self.hwnd, state)
            if total and state in (TBPF_NORMAL, TBPF_ERROR, TBPF_PAUSED):
                self._value(self._ptr, self.hwnd, key[1], 1000)
        except OSError:
            self._ptr = None

    def close(self) -> None:
        if self._ptr is not None:
            try:
                self._state(self._ptr, self.hwnd, TBPF_NOPROGRESS)
                self._release(self._ptr)
            except OSError:
                pass
            self._ptr = None


class DropTarget:
    """Links and files dragged onto the window (Windows: OLE's IDropTarget, through ctypes).
    ``on_drop(text, files)`` is called on the window's thread once something is dropped.
    Does nothing elsewhere, or if Windows refuses: dragging is only a convenience."""

    CF_UNICODETEXT, CF_HDROP = 13, 15

    def __init__(self, hwnd: int, on_drop) -> None:
        self.hwnd, self.on_drop = hwnd, on_drop
        self.ok = False
        self._accept = False
        if os.name != "nt" or not hwnd:
            return
        try:
            self._build()
            ctypes = self._ct
            ole32 = ctypes.oledll.ole32
            try:
                ole32.OleInitialize(None)  # (Tk's thread; already done is fine)
            except OSError:
                pass
            ole32.RegisterDragDrop(ctypes.c_void_p(hwnd), ctypes.byref(self._obj))
            self.ok = True
        except (OSError, AttributeError, ValueError):
            self.ok = False

    def _build(self) -> None:
        import ctypes
        from ctypes import wintypes
        self._ct, self._wt = ctypes, wintypes
        long_, ulong = ctypes.c_long, ctypes.c_ulong
        dword_p = ctypes.POINTER(wintypes.DWORD)
        proto = ctypes.WINFUNCTYPE
        # (POINTL is passed by value: 8 bytes, as one 64-bit number)
        types = [proto(long_, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),  # QueryInterface
                 proto(ulong, ctypes.c_void_p), proto(ulong, ctypes.c_void_p),                         # AddRef, Release
                 proto(long_, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int64, dword_p),  # DragEnter
                 proto(long_, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int64, dword_p),               # DragOver
                 proto(long_, ctypes.c_void_p),                                                        # DragLeave
                 proto(long_, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int64, dword_p)]  # Drop

        class VTable(ctypes.Structure):
            _fields_ = [(f"f{i}", t) for i, t in enumerate(types)]

        class Obj(ctypes.Structure):
            _fields_ = [("vtbl", ctypes.POINTER(VTable))]

        unknown = bytes.fromhex("00000000000000000000c00000000046")  # IID_IUnknown (as in memory)
        target = bytes.fromhex("22010000000000000000c00000000046")   # IID_IDropTarget

        def query(this, riid, ppv):
            iid = ctypes.string_at(riid, 16)
            if iid in (unknown, target):
                ppv[0] = this
                return 0
            ppv[0] = None
            return -2147467262  # E_NOINTERFACE

        def enter(this, data, keys, point, effect):
            self._accept = bool(data) and self._has_any(data)
            effect[0] = 1 if self._accept else 0  # DROPEFFECT_COPY / NONE
            return 0

        def over(this, keys, point, effect):
            effect[0] = 1 if self._accept else 0
            return 0

        def leave(this):
            self._accept = False
            return 0

        def drop(this, data, keys, point, effect):
            effect[0] = 0
            try:
                text, files = self.read(data)
                if text or files:
                    effect[0] = 1
                    self.on_drop(text, files)
            except Exception:  # noqa: BLE001 - never let an error cross back into Windows
                pass
            return 0

        self._funcs = [types[0](query), types[1](lambda this: 1), types[2](lambda this: 1),
                       types[3](enter), types[4](over), types[5](leave), types[6](drop)]
        self._vtbl = VTable(*self._funcs)
        self._obj = Obj(ctypes.pointer(self._vtbl))

    # -- reading what was dropped (an IDataObject)
    def _format(self, cf: int):
        ctypes, wt = self._ct, self._wt

        class FORMATETC(ctypes.Structure):
            _fields_ = [("cfFormat", wt.WORD), ("ptd", ctypes.c_void_p), ("dwAspect", wt.DWORD),
                        ("lindex", wt.LONG), ("tymed", wt.DWORD)]
        return FORMATETC(cf, None, 1, -1, 1)  # DVASPECT_CONTENT, TYMED_HGLOBAL

    def _method(self, data, index: int, proto):
        ctypes = self._ct
        vtbl = ctypes.cast(ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return proto(vtbl[index])

    def _has_any(self, data) -> bool:
        ctypes = self._ct
        query = self._method(data, 5, ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p))
        return any(query(data, ctypes.byref(self._format(cf))) == 0 for cf in (self.CF_HDROP, self.CF_UNICODETEXT))

    def read(self, data) -> tuple[str, list[str]]:
        """(text, files) held by the dropped data object."""
        ctypes, wt = self._ct, self._wt

        class STGMEDIUM(ctypes.Structure):
            _fields_ = [("tymed", wt.DWORD), ("hGlobal", ctypes.c_void_p), ("pUnkForRelease", ctypes.c_void_p)]

        get = self._method(data, 3, ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
                                                       ctypes.c_void_p))
        k32, shell32 = ctypes.windll.kernel32, ctypes.windll.shell32
        k32.GlobalLock.restype, k32.GlobalLock.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
        release = ctypes.windll.ole32.ReleaseStgMedium
        text, files = "", []
        for cf in (self.CF_HDROP, self.CF_UNICODETEXT):
            medium = STGMEDIUM()
            if get(data, ctypes.byref(self._format(cf)), ctypes.byref(medium)) != 0 or not medium.hGlobal:
                continue
            try:
                if cf == self.CF_HDROP:
                    n = shell32.DragQueryFileW(medium.hGlobal, 0xFFFFFFFF, None, 0)
                    for i in range(min(n, 500)):
                        buf = ctypes.create_unicode_buffer(32768)
                        if shell32.DragQueryFileW(medium.hGlobal, i, buf, 32768):
                            files.append(buf.value)
                else:
                    p = k32.GlobalLock(medium.hGlobal)
                    if p:
                        try:
                            text = ctypes.wstring_at(p)[:5_000_000]
                        finally:
                            k32.GlobalUnlock(medium.hGlobal)
            finally:
                release(ctypes.byref(medium))
        return text, files

    def close(self) -> None:
        if self.ok:
            try:
                self._ct.oledll.ole32.RevokeDragDrop(self._ct.c_void_p(self.hwnd))
            except OSError:
                pass
            self.ok = False
