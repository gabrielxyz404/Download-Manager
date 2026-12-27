"""Download queue: limits simultaneous downloads and persists the list to disk."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from .engine import DownloadTask, Status, sanitize_filename
from .paths import config_dir, default_download_dir  # noqa: F401 (re-exported)


MAIN_QUEUE = "main"  # "Principal": every download is in it unless moved to another queue


def task_from_dict(d: dict):
    if not isinstance(d, dict):
        raise TypeError("not a download")
    task = _task_from_dict(d)
    queue = d.get("queue")
    task.queue_id = queue if isinstance(queue, str) and queue else MAIN_QUEUE
    return task


def _task_from_dict(d: dict):
    if d.get("kind") == "torrent":
        from .torrent import TorrentTask
        return TorrentTask.from_dict(d)
    if d.get("kind") == "stream":
        from .stream import StreamTask
        return StreamTask.from_dict(d)
    if d.get("kind") == "ftp":
        from .ftp import FtpTask
        return FtpTask.from_dict(d)
    if d.get("kind") == "video":
        from .video import VideoTask
        return VideoTask.from_dict(d)
    return DownloadTask.from_dict(d)


NET_PROBE_S = 20     # while a download waits for the internet: how often to look
NET_RETRY_MAX = 5    # times one download is restarted that way (per run of the app)


class DownloadManager:
    def __init__(self, max_active: int = 3, db_path: str | Path | None = None,
                 auto_resume: bool = False):
        self.max_active = max_active  # (the main queue's limit)
        # Other queues (like other download managers' "queues"): id -> downloads at a time.
        # A download in a queue that no longer exists counts as the main queue's.
        self.queue_limits: dict[str, int] = {}
        self.mode_connections: int | None = None  # "Baixa" speed mode: new downloads use at most this
        self.db_path = Path(db_path) if db_path else config_dir() / "downloads.json"
        self.tasks: list[DownloadTask] = []
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._last_saved: str | None = None
        self._resume_ids: set[str] = set()
        self._signature: tuple = ()
        self.folder_rules = None  # (base folder, category rules) -> category folders, or None
        self.on_change = None  # set by the service: called when a download stops/finishes
        self.retry_when_online = True  # a download that failed for lack of internet restarts once it is back
        self._net_waiting: set[str] = set()
        self._net_tries: dict[str, int] = {}
        self._net_thread: threading.Thread | None = None
        self._net_stop = threading.Event()
        self.host_limits: dict = {}  # user's max connections per site ("lento.com": 2)
        self.keep_awake = True      # Windows must not go to sleep in the middle of downloads
        self.mark_internet = True   # finished files carry Windows' "came from the internet" mark
        from .hostmemory import HostMemory
        self.host_memory = HostMemory(self.db_path.with_name("hosts.json"))
        from .system import Awake
        self._awake = Awake(lambda: self.keep_awake and any(t.is_running() for t in list(self.tasks)))
        self.load(auto_resume)

    # ------------------------------------------------------------- persistence
    def load(self, auto_resume: bool = False) -> None:
        """Load the saved list. With ``auto_resume``, downloads that were running when the
        app closed (or the computer crashed / lost power) are queued again."""
        try:
            text = self.db_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = ""  # not text at all: damaged (kept aside below)
        except OSError:
            return
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            try:  # a complete list followed by stray bytes (a disk hiccup): keep the list
                data = json.JSONDecoder().raw_decode(text.lstrip())[0]
            except (ValueError, RecursionError):
                data = None
            from .settings import keep_damaged
            keep_damaged(self.db_path)
        tasks = data.get("tasks") if isinstance(data, dict) else None
        if not isinstance(tasks, list):
            # Damaged list: kept aside as downloads.json.bad, never silently emptied for good
            # (before: the next save replaced it with an empty list, or the app would not start).
            from .settings import keep_damaged
            keep_damaged(self.db_path)
            return
        active = (Status.QUEUED, Status.CONNECTING, Status.DOWNLOADING)
        self.tasks = []
        dropped = False
        for d in tasks:
            try:
                task = task_from_dict(d)
            except Exception:  # one damaged entry must not cost the others
                dropped = True
                continue
            if auto_resume and d.get("status") in active:
                task.status = Status.QUEUED
            task.on_done = self._task_done
            task.on_change = self._task_changed
            if hasattr(task, "state_dir"):
                task.state_dir = str(self.db_path.parent / "torrents")
            if getattr(task, "leftovers", None):  # temporary copies left behind last time
                from .engine import _remove_quietly
                task.leftovers = [p for p in task.leftovers if not _remove_quietly(p)]
            self.tasks.append(task)
        if dropped:
            from .settings import keep_damaged
            keep_damaged(self.db_path)

    def save(self) -> None:
        # One save at a time, from reading the list to replacing the file: engine, bridge,
        # timer and window threads all save. Before, a save that read the list earlier could
        # write after a later one (a removed download came back) or two writers shared the
        # temporary file (the list file was left broken - and then the whole list was lost).
        with self._save_lock:
            self._save()

    def _save(self) -> None:
        with self._lock:
            items = [{**t.to_dict(), "queue": self.queue_of(t)} for t in self.tasks]
            for d in items:
                if d["id"] in self._resume_ids:
                    d["status"] = Status.QUEUED  # was running when the app was closed
        # (outside the list's lock - downloads do not wait for it - and without indent: the fast
        # C encoder, 8 ms instead of 42 ms for 3000 downloads; the list is saved every few seconds)
        payload = json.dumps({"tasks": items})
        if payload == self._last_saved:
            return
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.db_path.with_suffix(".tmp")
            try:
                tmp.unlink()  # (made anew below, so it never keeps a looser mode from before)
            except FileNotFoundError:
                pass
            # Holds login cookies: readable by this user only, from the first byte (a chmod
            # after writing left a moment when other users of the computer could read it).
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(payload.encode("utf-8"))
            os.replace(tmp, self.db_path)
            self._last_saved = payload
        except OSError:
            pass

    # -------------------------------------------------------------- operations
    def add(self, url: str, dest_dir: str | None = None, connections: int = 8,
            start: bool = True, filename: str | None = None,
            headers: dict | None = None, cookies: dict | None = None,
            final_url: str | None = None, auto_folder: bool = False,
            page: str = "", expect: dict | None = None, now: bool = False,
            post: dict | None = None, mirrors: list | None = None) -> DownloadTask:
        """``auto_folder``: ``dest_dir`` is only the base; the category folder inside it is
        chosen once the real file name is known."""
        if url.strip().lower().startswith(("ftp://", "ftps://")):
            from .ftp import FtpTask
            task = FtpTask(url.strip(), dest_dir or default_download_dir(), connections, filename)
            if auto_folder and self.folder_rules is not None:
                from .categories import folder_for
                task.dest_dir = folder_for(task.dest_dir, task.filename, url, page, self.folder_rules)
            return self.add_task(task, start, now)
        task = DownloadTask(url.strip(), dest_dir or default_download_dir(), connections,
                            filename=sanitize_filename(filename) if filename else None,
                            headers=headers, cookies=cookies, final_url=final_url)
        task.expect = expect  # what the browser received: the app must get the same file
        task.post = post  # (a form's POST, repeated by the app: see DownloadTask.post)
        task.mirrors = list(mirrors or [])  # (the same file on other servers)
        if auto_folder and self.folder_rules is not None:
            from .categories import folder_for
            base, rules = task.dest_dir, self.folder_rules
            task.choose_folder = lambda name, url: folder_for(base, name, url, page, rules)
        return self.add_task(task, start, now)

    def _task_changed(self, task) -> None:
        """The file name / place became known: save the list (not a 'finished' event)."""
        self.save()

    def _task_done(self, task) -> None:
        if task.status == Status.ERROR and getattr(task, "network_failed", False) and self.retry_when_online:
            self._wait_for_network(task)
        if self.on_change:
            self.on_change(task)

    # -- "the internet is back": downloads that failed for lack of it start again by themselves
    def _wait_for_network(self, task) -> None:
        with self._lock:
            tries = self._net_tries.get(task.id, 0)
            if tries >= NET_RETRY_MAX:
                return  # (it failed again and again even with a line: leave it to the user)
            self._net_tries[task.id] = tries + 1
            self._net_waiting.add(task.id)
            if self._net_thread is None or not self._net_thread.is_alive():
                self._net_thread = threading.Thread(target=self._network_watch, name="net-watch", daemon=True)
                self._net_thread.start()

    def _network_watch(self) -> None:
        """Only while some download waits for the line: every NET_PROBE_S, a quick connection to
        its server (nothing is downloaded). Once it answers, the download is queued again."""
        while not self._net_stop.wait(NET_PROBE_S):
            with self._lock:
                waiting = [t for t in self.tasks if t.id in self._net_waiting and t.status == Status.ERROR]
                self._net_waiting = {t.id for t in waiting}
                if not waiting:
                    self._net_thread = None
                    return
            back = [t for t in waiting if self._reachable(t.url)]
            if back:
                with self._lock:
                    for t in back:
                        self._net_waiting.discard(t.id)
                        if t.status == Status.ERROR:
                            t.status = Status.QUEUED
                self.tick()
                if self.on_change:
                    for t in back:
                        self.on_change(t)

    @staticmethod
    def _reachable(url: str) -> bool:
        import socket
        import urllib.parse
        try:
            parts = urllib.parse.urlsplit(url)
            host = parts.hostname
            port = parts.port or (443 if parts.scheme == "https" else 21 if parts.scheme == "ftp" else 80)
            if not host:
                return False
            from . import proxy
            route = proxy.route(parts.scheme, host)
            if route is not None and route.host:
                host, port = route.host, route.port  # (through a proxy: the proxy must answer)
            with socket.create_connection((host, port), timeout=5):
                return True
        except (OSError, ValueError):
            return False

    def find_duplicate(self, url: str, final_url: str | None = None):
        """A download of the same link already in the list (the most recent one), or None.
        The original link and the final address both count: signed addresses change every time."""
        def norm(u):
            return (u or "").strip().split("#", 1)[0]
        keys = {norm(url)} | ({norm(final_url)} if final_url else set())
        keys.discard("")
        with self._lock:
            for t in reversed(self.tasks):
                if norm(t.url) in keys or (getattr(t, "_final_url", None) and norm(t._final_url) in keys):
                    return t
        return None

    def add_task(self, task, start: bool = True, now: bool = False):
        """Add any task object (DownloadTask or video.VideoTask). ``now``: start it at once even
        when the limit of simultaneous downloads is reached (a download the user just clicked
        in the browser: the browser would have started it; the limit is for the queue)."""
        task.on_done = self._task_done
        task.on_change = self._task_changed
        if hasattr(task, "state_dir"):  # (a torrent: what it needs to resume lives next to the list)
            task.state_dir = str(self.db_path.parent / "torrents")
        if hasattr(task, "mark_internet"):
            task.mark_internet = self.mark_internet
        if hasattr(task, "mark_internet") and getattr(task, "kind", "") != "torrent":
            task.host_memory = self.host_memory
            from .hostmemory import limit_for
            limit = limit_for(self.host_limits, task.url)
            if limit:
                task.connections = min(task.connections, limit)
        if self.mode_connections and getattr(task, "kind", "") != "torrent":
            task.connections = max(1, min(task.connections, self.mode_connections))
        if not start:
            task.status = Status.PAUSED
        with self._lock:
            self.tasks.append(task)
        if start and now:
            task.start()
        self.tick()
        return task

    def resume(self, task: DownloadTask) -> None:
        if task.status in (Status.PAUSED, Status.ERROR):
            task.status = Status.QUEUED
        elif task.is_running() and getattr(getattr(task, "_stop", None), "is_set", lambda: False)():
            # Paused a moment ago and still stopping (its status is not "Pausado" yet): resume it
            # as soon as it has stopped, instead of ignoring the click.
            task.resume_when_stopped = True
        self.tick()

    def pause(self, task: DownloadTask) -> None:
        task.resume_when_stopped = False
        task.pause()
        self.save()

    def remove(self, task: DownloadTask, delete_files: bool = False) -> None:
        task.pause()
        task.wait(5)
        with self._lock:
            if task in self.tasks:
                self.tasks.remove(task)
        if hasattr(task, "files_to_remove"):  # a torrent: its own files (if asked), never the folder
            if delete_files:
                for p in task.files_to_remove():
                    try:
                        os.remove(p)
                    except OSError:
                        pass
                    parent = os.path.dirname(p)  # (folders of the torrent left empty go too)
                    while os.path.normcase(parent).startswith(os.path.normcase(task.path + os.sep)) \
                            or os.path.normcase(parent) == os.path.normcase(task.path):
                        try:
                            os.rmdir(parent)
                        except OSError:
                            break
                        parent = os.path.dirname(parent)
            task.forget()
        elif delete_files and task.path:
            for p in (task.path + ".part", task.path + ".part.json"):
                try:
                    os.remove(p)
                except OSError:
                    pass
            if task.status == Status.COMPLETED:
                try:
                    os.remove(task.path)
                except OSError:
                    pass
        self.save()

    def reorder(self, tasks: list, where) -> None:
        """Order of the queue (the list's order: the first waiting ones start first).
        ``where``: "top", "up", "down", "bottom", or a download to put them just before
        (dragging in the list). Several chosen ones move together, keeping their order."""
        with self._lock:
            moving = [t for t in self.tasks if t in tasks]
            if not moving:
                return
            rest = [t for t in self.tasks if t not in moving]
            first = self.tasks.index(moving[0])
            last = self.tasks.index(moving[-1])
            if where == "top":
                at = 0
            elif where == "bottom":
                at = len(rest)
            elif where == "up":
                before = [t for t in self.tasks[:first] if t not in moving]
                at = max(0, len(before) - 1)
            elif where == "down":
                after = [t for t in self.tasks[last + 1:] if t not in moving]
                at = len(rest) - len(after) + (1 if after else 0)
            elif where in rest:
                at = rest.index(where)
            else:
                return
            self.tasks = rest[:at] + moving + rest[at:]
        self._signature = ()  # (saved at the next tick)
        self.tick()

    def queue_of(self, task) -> str:
        q = getattr(task, "queue_id", MAIN_QUEUE)
        return q if q in self.queue_limits else MAIN_QUEUE

    def limit_of(self, queue: str) -> int:
        n = self.max_active if queue == MAIN_QUEUE else self.queue_limits.get(queue, self.max_active)
        return max(1, int(n or 1))

    def move_to_queue(self, task, queue: str) -> None:
        task.queue_id = queue if queue in self.queue_limits else MAIN_QUEUE
        self._signature = ()  # (saved at the next tick)
        self.tick()

    def resume_all(self, queue: str | None = None) -> None:
        """Queue again every paused / failed download (of one queue only, if given)."""
        for t in list(self.tasks):
            if t.status in (Status.PAUSED, Status.ERROR) and (queue is None or self.queue_of(t) == queue):
                t.status = Status.QUEUED
        self.tick()

    def pause_queue(self, queue: str) -> None:
        for t in list(self.tasks):
            if self.queue_of(t) == queue:
                t.resume_when_stopped = False
                t.pause()
        self.save()

    def all_finished(self) -> bool:
        return bool(self.tasks) and not any(
            t.is_running() or t.status == Status.QUEUED for t in self.tasks)

    def pause_all(self) -> None:
        for t in list(self.tasks):
            t.resume_when_stopped = False
            t.pause()
        for t in list(self.tasks):
            t.wait(5)
        self.save()

    def shutdown(self) -> None:
        """Pause everything for app exit, remembering what was active for next start."""
        self._net_stop.set()
        self._resume_ids = {t.id for t in self.tasks
                            if t.is_running() or t.status in (Status.QUEUED, Status.CONNECTING)}
        self.pause_all()

    def tick(self) -> None:
        """Start queued downloads while there are free slots. Call periodically."""
        with self._lock:
            running: dict[str, int] = {}
            for t in self.tasks:
                if t.is_running():
                    q = self.queue_of(t)
                    running[q] = running.get(q, 0) + 1
            for t in self.tasks:
                if getattr(t, "resume_when_stopped", False) and not t.is_running():
                    t.resume_when_stopped = False
                    if t.status == Status.PAUSED:
                        t.status = Status.QUEUED
            for t in self.tasks:  # each queue up to its own limit
                q = self.queue_of(t)
                if t.status == Status.QUEUED and not t.is_running() and running.get(q, 0) < self.limit_of(q):
                    t.start()
                    running[q] = running.get(q, 0) + 1
            running = sum(running.values())
            if running and self.keep_awake:
                self._awake.poke()
            signature = tuple((t.id, t.status, t.path) for t in self.tasks)
        if signature != self._signature:  # only touch the disk when something changed
            self._signature = signature
            self.save()
