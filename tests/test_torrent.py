"""Torrents: a real local swarm (a seeding libtorrent session on 127.0.0.1) - .torrent files,
magnet links, choosing files, pause / resume, the saved list, removing, installing."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from flowdl import torrent
from flowdl.status import Status

lt = torrent.load()

LOCAL = {"listen_interfaces": "127.0.0.1:0", "enable_dht": False, "enable_lsd": False,
         "enable_upnp": False, "enable_natpmp": False, "allow_multiple_connections_per_ip": True}


def wait(cond, secs=30.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def make_swarm(home: str):
    """Another computer sharing a folder of three files: (folder, {path: bytes}, .torrent bytes,
    its session, its handle). Peers reach it at ("127.0.0.1", session.listen_port())."""
    import warnings
    src = os.path.join(home, "seed")
    os.makedirs(os.path.join(src, "Album", "extras"), exist_ok=True)
    files = {"Album/a.bin": os.urandom(3_000_000), "Album/b.bin": os.urandom(1_000_000),
             "Album/extras/c.txt": b"ola " * 1000}
    for rel, data in files.items():
        with open(os.path.join(src, *rel.split("/")), "wb") as f:
            f.write(data)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        fs = lt.file_storage()
        lt.add_files(fs, os.path.join(src, "Album"))
        ct = lt.create_torrent(fs, 64 * 1024)
        lt.set_piece_hashes(ct, src)
        data = lt.bencode(ct.generate())
    seed = lt.session(LOCAL)
    p = lt.add_torrent_params()
    p.ti = lt.torrent_info(lt.bdecode(data))
    p.save_path = src
    handle = seed.add_torrent(p)
    assert wait(lambda: handle.status().is_seeding, 20)
    return src, files, data, seed, handle


@unittest.skipIf(lt is None, "libtorrent não instalada")
class TorrentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.mkdtemp()
        cls.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": cls.home, "APPDATA": cls.home})
        cls.env.start()
        cls.over = mock.patch.dict(torrent.SESSION_OVERRIDES, LOCAL)
        cls.over.start()
        cls.src, cls.files, cls.torrent_bytes, cls.seed, cls.seed_handle = make_swarm(cls.home)
        cls.peers = mock.patch.object(torrent, "EXTRA_PEERS", [("127.0.0.1", cls.seed.listen_port())])
        cls.peers.start()

    @classmethod
    def tearDownClass(cls):
        cls.peers.stop()
        cls.over.stop()
        cls.env.stop()
        del cls.seed
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self):
        self.dl = tempfile.mkdtemp(dir=self.home)
        self.seed_handle.set_upload_limit(-1)
        self._made = []

    def tearDown(self):
        # Every test uses the same torrent: one left in the shared session (still closing, or
        # a test that failed) made the next test see "já está a ser baixado noutra linha".
        for t in self._made:
            t.pause()
            t.wait(20)
        s = torrent._session
        if s is not None:
            wait(lambda: not s.tasks, 15)

    def same(self, rel: str) -> bool:
        path = os.path.join(self.dl, *rel.split("/"))
        if not os.path.isfile(path):
            return False
        with open(path, "rb") as f:
            return f.read() == self.files[rel]

    def task(self, info, wanted=None):
        t = torrent.TorrentTask(self.dl, info["params"], wanted, info["name"], info["magnet"],
                                size=info["size"])
        t.state_dir = os.path.join(self.home, "estado")
        self._made.append(t)
        return t

    # -- reading
    def test_reads_a_torrent_file(self):
        info = torrent.read_torrent_file(self.torrent_bytes)
        self.assertEqual(info["name"], "Album")
        self.assertEqual(sorted(f["path"] for f in info["files"]), sorted(self.files))  # (no padding files)
        self.assertEqual(info["size"], sum(len(v) for v in self.files.values()))
        self.assertTrue(torrent.is_magnet(info["magnet"]))
        for bad in (b"", b"<html>nada</html>", b"d4:spam" * 3):
            with self.assertRaises(ValueError):
                torrent.read_torrent_file(bad)

    def test_recognises_links(self):
        self.assertTrue(torrent.looks_like_torrent("magnet:?xt=urn:btih:" + "a" * 40))
        self.assertTrue(torrent.looks_like_torrent("https://site.org/linux.iso.torrent?x=1"))
        self.assertFalse(torrent.looks_like_torrent("https://site.org/linux.iso"))
        self.assertFalse(torrent.looks_like_torrent("magnet:?dn=sem-hash"))

    # -- downloading
    def test_downloads_every_file(self):
        t = self.task(torrent.read_torrent_file(self.torrent_bytes))
        t.start()
        self.assertTrue(wait(lambda: t.status == Status.COMPLETED, 60), (t.status, t.error))
        for rel in self.files:
            self.assertTrue(self.same(rel), rel)
        self.assertEqual(t.progress, 1.0)
        self.assertEqual(t.path, os.path.join(self.dl, "Album"))
        self.assertEqual(t.category, "Torrents")

    def test_only_the_chosen_files(self):
        info = torrent.read_torrent_file(self.torrent_bytes)
        pick = [f["index"] for f in info["files"] if f["path"].endswith("c.txt")]
        t = self.task(info, pick)
        t.start()
        self.assertTrue(wait(lambda: t.status == Status.COMPLETED, 60), (t.status, t.error))
        self.assertTrue(self.same("Album/extras/c.txt"))
        self.assertFalse(self.same("Album/a.bin"))
        self.assertEqual(t.size, len(self.files["Album/extras/c.txt"]))

    def test_magnet_link_gets_the_file_list_then_downloads(self):
        magnet = torrent.read_torrent_file(self.torrent_bytes)["magnet"]
        info = torrent.fetch_metadata(magnet, timeout=30)
        self.assertEqual(sorted(f["path"] for f in info["files"]), sorted(self.files))
        self.assertFalse(os.listdir(self.dl))  # (only the list: nothing downloaded yet)
        t = self.task(info)
        t.start()
        self.assertTrue(wait(lambda: t.status == Status.COMPLETED, 60), (t.status, t.error))
        self.assertTrue(self.same("Album/a.bin"))

    def test_magnet_nobody_answers_can_be_cancelled(self):
        stop = threading.Event()
        threading.Timer(1.0, stop.set).start()
        with mock.patch.object(torrent, "EXTRA_PEERS", []):
            with self.assertRaises(InterruptedError):
                torrent.fetch_metadata("magnet:?xt=urn:btih:" + "b" * 40, stop=stop)

    def test_pause_keeps_what_was_done_and_resumes(self):
        self.seed_handle.set_upload_limit(400_000)  # (session limits spare local peers)
        t = self.task(torrent.read_torrent_file(self.torrent_bytes))
        t.start()
        self.assertTrue(wait(lambda: t.downloaded > 800_000, 30), t.status)
        t.pause()
        t.wait(20)
        self.assertEqual(t.status, Status.PAUSED)
        done = t.downloaded
        self.assertTrue(os.path.isfile(os.path.join(t.state_dir, f"{t.id}.resume")))
        t.start()
        self.assertTrue(wait(lambda: t.status == Status.DOWNLOADING or t.status == Status.COMPLETED, 30))
        # Not from zero: checked, then carried on. (A few status rounds to count what was kept;
        # from zero at 400 KB/s it would need over 2 s to get back here.)
        self.assertTrue(wait(lambda: t.downloaded >= done * 0.9, 1.5), (t.downloaded, done))
        self.seed_handle.set_upload_limit(-1)
        self.assertTrue(wait(lambda: t.status == Status.COMPLETED, 60), (t.status, t.error))
        self.assertTrue(self.same("Album/a.bin"))

    def test_speed_limit_of_one_download(self):
        t = self.task(torrent.read_torrent_file(self.torrent_bytes))
        t.speed_limit = 300_000
        t.start()
        self.assertTrue(wait(lambda: t.downloaded > 0, 30))
        time.sleep(2.5)
        self.assertLess(t.downloaded, 2_000_000)
        t.pause()
        t.wait(20)

    # -- the list
    def test_saved_list_and_removing_with_files(self):
        from flowdl.manager import DownloadManager
        db = os.path.join(self.home, f"lista-{time.time_ns()}.json")
        m = DownloadManager(db_path=db)
        t = self.task(torrent.read_torrent_file(self.torrent_bytes))
        m.add_task(t, start=False)
        self.assertEqual(t.state_dir, os.path.join(self.home, "torrents"))
        m.save()
        with open(db, encoding="utf-8") as f:
            saved = json.load(f)["tasks"][0]
        self.assertEqual(saved["kind"], "torrent")
        self.assertNotIn("params", saved)  # (kept beside the list, not inside it)
        m2 = DownloadManager(db_path=db)
        t2 = m2.tasks[0]
        self.assertIsInstance(t2, torrent.TorrentTask)
        self.assertEqual((t2.filename, t2.size, t2.status), ("Album", t.size, Status.PAUSED))
        m2.resume(t2)
        self.assertTrue(wait(lambda: t2.status == Status.COMPLETED, 60), (t2.status, t2.error))
        on_disk = {rel: os.path.getsize(os.path.join(self.dl, *rel.split("/")))
                   if os.path.exists(os.path.join(self.dl, *rel.split("/"))) else None for rel in self.files}
        self.assertTrue(all(self.same(rel) for rel in self.files),
                        (t2.size, t2.downloaded, t2.path, t2.wanted, on_disk, os.listdir(self.dl)))
        state = os.path.join(t2.state_dir, f"{t2.id}.resume")
        self.assertTrue(os.path.isfile(state))
        m2.remove(t2, delete_files=True)
        self.assertFalse(os.path.exists(os.path.join(self.dl, "Album")))
        self.assertFalse(os.path.exists(state))

    def test_damaged_entry_is_refused(self):
        with self.assertRaises(ValueError):
            torrent.TorrentTask.from_dict({"kind": "torrent", "id": 3})

    def test_lost_resume_data_is_an_error_not_a_crash(self):
        t = torrent.TorrentTask(self.dl, b"", None, "x", "magnet:?xt=urn:btih:" + "c" * 40)
        t.state_dir = os.path.join(self.home, "nada")
        t.start()
        self.assertTrue(wait(lambda: t.status == Status.ERROR, 10))
        self.assertIn("adicione-o de novo", t.error)


class InstallTests(unittest.TestCase):
    """The library comes from PyPI, checked against a fixed SHA-256 (served locally here)."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.home, "APPDATA": self.home})
        self.env.start()
        self.site = tempfile.mkdtemp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=self.site))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.env.stop()
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.site, ignore_errors=True)

    def wheel(self, members: dict) -> tuple[str, str, int]:
        path = os.path.join(self.site, "lt.whl")
        with zipfile.ZipFile(path, "w") as z:
            for name, data in members.items():
                z.writestr(name, data)
        with open(path, "rb") as f:
            data = f.read()
        return self.base + "/lt.whl", hashlib.sha256(data).hexdigest(), len(data)

    def test_wrong_checksum_is_not_installed(self):
        url, _sha, size = self.wheel({"libtorrent/__init__.cpython-312-x86_64-linux-gnu.so": b"x"})
        ok, msg = torrent.install(wheel=(url, "0" * 64, size))
        self.assertFalse(ok)
        self.assertIn("checksum", msg)
        self.assertIsNone(torrent._own_copy())

    def test_broken_module_is_removed(self):
        url, sha, size = self.wheel({"libtorrent/__init__.cpython-312-x86_64-linux-gnu.so": b"nao e um modulo",
                                     "../fora.txt": b"nunca"})
        ok, msg = torrent.install(wheel=(url, sha, size))
        self.assertFalse(ok)
        self.assertIn("não arrancou", msg)
        self.assertFalse(os.path.exists(torrent.lib_home()))
        self.assertFalse(os.path.exists(os.path.join(self.home, "fora.txt")))

    def test_archive_without_the_module_is_refused(self):
        url, sha, size = self.wheel({"outra/coisa.py": b"print(1)"})
        ok, msg = torrent.install(wheel=(url, sha, size))
        self.assertFalse(ok)
        self.assertIn("não é o esperado", msg)

    def test_known_platforms_are_pinned(self):
        for (plat, bits, ver), (url, sha, size) in torrent.WHEELS.items():
            self.assertTrue(url.startswith("https://files.pythonhosted.org/"), url)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            self.assertIn(f"cp{ver[0]}{ver[1]}", url)
            self.assertGreater(size, 1_000_000)


class LinkTests(unittest.TestCase):
    """How torrents reach the app: the browser (right-click on a magnet link) and Windows."""

    def call(self, path, payload, origin=""):
        from flowdl.bridge import handle_request
        got = []
        headers = {"x-flowdl": "1", **({"origin": origin} if origin else {})}
        code, _reply = handle_request("POST", path, headers, json.dumps(payload).encode(), got.append)
        return code, got

    def test_magnet_from_the_browser(self):
        from flowdl.nativehost import EXTENSION_ID
        magnet = "magnet:?xt=urn:btih:" + "a" * 40 + "&dn=Linux"
        code, got = self.call("/add", {"url": magnet}, f"chrome-extension://{EXTENSION_ID}")
        self.assertEqual(code, 200)
        self.assertEqual((got[0]["kind"], got[0]["source"]), ("torrent", magnet))
        code, got = self.call("/add", {"url": "magnet:?dn=sem-hash"})
        self.assertEqual((code, got), (400, []))

    def test_torrent_file_only_from_this_computer(self):
        from flowdl.nativehost import EXTENSION_ID
        folder = tempfile.mkdtemp()
        try:
            path = os.path.join(folder, "x.torrent")
            with open(path, "wb") as f:
                f.write(b"d4:infod4:name1:xee")
            code, got = self.call("/torrent", {"source": path})  # (Windows opening the file)
            self.assertEqual(code, 200)
            self.assertEqual(got[0]["source"], os.path.abspath(path))
            code, got = self.call("/torrent", {"source": path}, f"chrome-extension://{EXTENSION_ID}")
            self.assertEqual((code, got), (400, []))  # (the extension never names files on disk)
            code, got = self.call("/torrent", {"source": os.path.join(folder, "nao.txt")})
            self.assertEqual(code, 400)
            code, got = self.call("/torrent", {"source": "https://site.org/x.torrent"},
                                  "https://site-qualquer.com")
            self.assertEqual(code, 403)  # (web pages never)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_command_line_arguments(self):
        from flowdl.service import open_argument
        magnet = "magnet:?xt=urn:btih:" + "a" * 40
        self.assertEqual(open_argument(["--open", magnet]), magnet)
        self.assertEqual(open_argument([magnet]), magnet)
        self.assertEqual(open_argument(["--background"]), None)
        self.assertEqual(open_argument(["https://site.org/f.zip"]), None)  # (the command line downloader)

    def test_running_copy_receives_it(self):
        from flowdl.bridge import BrowserBridge
        from flowdl.service import _send_to_instance
        got = []
        bridge = BrowserBridge(got.append, port=0)
        bridge.start()
        try:
            magnet = "magnet:?xt=urn:btih:" + "c" * 40
            self.assertTrue(_send_to_instance("/torrent", {"source": magnet}, port=bridge.port))
            self.assertEqual(got[0]["source"], magnet)
        finally:
            bridge.stop()


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


if __name__ == "__main__":
    unittest.main()
