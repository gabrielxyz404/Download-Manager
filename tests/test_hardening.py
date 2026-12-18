"""Security fixes from the 0.9.33 audit: each test checks one finding stays fixed."""

import io
import json
import os
import stat
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

EXT = {"origin": "chrome-extension://iomfaojagjphjdphkipgejgebijmpfph", "x-flowdl": "1"}


class TempConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"APPDATA": self.tmp.name} if os.name == "nt" else {"XDG_CONFIG_HOME": self.tmp.name}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class BridgeKeyTests(TempConfig):
    def test_key_is_made_once_and_kept_private(self):
        from flowdl.bridge import KEY_FILE, bridge_key
        from flowdl.paths import config_dir
        key = bridge_key()
        self.assertGreaterEqual(len(key), 32)
        self.assertEqual(bridge_key(), key)
        if os.name != "nt":
            mode = stat.S_IMODE(os.stat(config_dir() / KEY_FILE).st_mode)
            self.assertEqual(mode & 0o077, 0)

    def test_requests_without_the_key_are_refused(self):
        """Any program of the computer could reach the port; only who has the key is heard."""
        from flowdl.bridge import handle_request
        got = []
        body = json.dumps({"url": "https://site.com/f.zip"}).encode()
        code, reply = handle_request("POST", "/add", EXT, body, got.append, key="k" * 40)
        self.assertEqual((code, reply.get("error")), (403, "chave"))
        code, _ = handle_request("POST", "/add", {**EXT, "x-flowdl-key": "errada"}, body, got.append, key="k" * 40)
        self.assertEqual(code, 403)
        self.assertEqual(got, [])
        code, _ = handle_request("POST", "/add", {**EXT, "x-flowdl-key": "k" * 40}, body, got.append, key="k" * 40)
        self.assertEqual(code, 200)
        self.assertEqual(len(got), 1)
        called = []
        code, _ = handle_request("POST", "/control", EXT, b"{}", got.append,
                                 api=lambda *a: called.append(a) or (200, {}), key="k" * 40)
        self.assertEqual((code, called), (403, []))

    def test_an_extension_too_old_for_the_key_is_told_to_update(self):
        from flowdl.bridge import handle_request
        seen = []
        handle_request("POST", "/add", {**EXT, "x-flowdl-ext": "0.9.14"}, b"{}", None, key="k" * 40,
                       on_outdated=lambda: seen.append(1))
        self.assertEqual(seen, [1])
        handle_request("POST", "/add", {"origin": "", "x-flowdl": "1"}, b"{}", None, key="k" * 40,
                       on_outdated=lambda: seen.append(2))
        self.assertEqual(seen, [1])  # (a local program without the key: not an extension)

    def test_ping_proves_the_app_has_the_key(self):
        """The extension sends nothing private until the answer proves it is our app."""
        from flowdl.bridge import handle_request, key_proof
        code, reply = handle_request("GET", "/ping", {**EXT, "x-flowdl-nonce": "n" * 16}, b"", None, key="k" * 40)
        self.assertEqual(code, 200)
        self.assertEqual(reply["proof"], key_proof("k" * 40, "n" * 16))
        self.assertNotIn("k" * 40, json.dumps(reply))
        _, reply = handle_request("GET", "/ping", EXT, b"", None, key="k" * 40)
        self.assertNotIn("proof", reply)

    def test_native_host_gives_the_key_without_starting_the_app(self):
        from flowdl import nativehost
        from flowdl.bridge import bridge_key
        msg = json.dumps({"want": "key"}).encode()
        stdin = mock.Mock(buffer=io.BytesIO(struct.pack("<I", len(msg)) + msg))
        out = io.BytesIO()
        with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", mock.Mock(buffer=out)), \
                mock.patch("subprocess.Popen") as popen:
            self.assertEqual(nativehost.serve(), 0)
        popen.assert_not_called()
        data = out.getvalue()
        size = struct.unpack("<I", data[:4])[0]
        self.assertEqual(json.loads(data[4:4 + size]), {"key": bridge_key()})


class Echo(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []
    redirect_to = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).seen.append((self.server.server_port, self.headers.get("Cookie"),
                                self.headers.get("Authorization")))
        if self.path == "/go":
            self.send_response(302)
            self.send_header("Location", type(self).redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


class RedirectCredentialTests(unittest.TestCase):
    def test_credentials_stay_with_the_first_port(self):
        """A redirect to another port of the same host is another service: no cookie, no login."""
        from flowdl import net
        servers = [ThreadingHTTPServer(("127.0.0.1", 0), Echo) for _ in range(2)]
        for s in servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            a, b = (s.server_port for s in servers)
            Echo.seen, Echo.redirect_to = [], f"http://127.0.0.1:{b}/f"
            conn = net.Connection(timeout=5)
            resp = conn.get(f"http://127.0.0.1:{a}/go", {"Authorization": "Bearer x"},
                            cookies={"127.0.0.1": "sessao=1"})
            resp.read(1 << 16)
            conn.close()
            self.assertEqual(Echo.seen[0], (a, "sessao=1", "Bearer x"))
            self.assertEqual(Echo.seen[1][0], b)
            self.assertIsNone(Echo.seen[1][2])
        finally:
            for s in servers:
                s.shutdown()
                s.server_close()


class InflateTests(unittest.TestCase):
    def test_a_compression_bomb_is_stopped(self):
        from flowdl.engine import _inflate
        bomb = zlib.compress(b"\0" * (300 << 20), 9)
        inflate = zlib.decompressobj()
        written = 0
        with self.assertRaises(RuntimeError):
            for piece in _inflate(inflate, bomb, len(bomb), 0):
                self.assertLessEqual(len(piece), 4 << 20)
                written += len(piece)
        self.assertLess(written, 80 << 20)

    def test_normal_compressed_data_comes_out_whole(self):
        from flowdl.engine import _inflate
        data = os.urandom(1 << 20) * 3
        packed = zlib.compress(data)
        out = b"".join(_inflate(zlib.decompressobj(), packed, len(packed), 0))
        self.assertEqual(out, data)


class NameTests(unittest.TestCase):
    def test_hidden_direction_marks_are_removed(self):
        """'foto\u202egpj.exe' shows as 'fotoexe.jpg' in Explorer: a program dressed as a photo."""
        from flowdl.engine import sanitize_filename
        self.assertEqual(sanitize_filename("foto\u202egpj.exe"), "fotogpj.exe")
        self.assertEqual(sanitize_filename("a\u200bb\u2066c.zip"), "abc.zip")
        self.assertEqual(sanitize_filename("relatório ação.pdf"), "relatório ação.pdf")


class LimitTests(unittest.TestCase):
    def test_huge_batch_range_is_cut_without_building_it(self):
        import time
        from flowdl.batch import MAX_LINKS, expand
        t = time.monotonic()
        links = expand("https://s.com/[0-99999999999].jpg")
        self.assertEqual(len(links), MAX_LINKS)
        self.assertLess(time.monotonic() - t, 2)
        self.assertEqual(expand("https://s.com/[0-9999999999999999999999].jpg"),
                         ["https://s.com/[0-9999999999999999999999].jpg"])

    def test_huge_dash_repeat_and_width_are_bounded(self):
        from flowdl import stream
        mpd = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static">
<Period><AdaptationSet contentType="audio"><SegmentTemplate media="https://c.com/t$Time$.m4s">
<SegmentTimeline><S t="0" d="1" r="999999999999"/></SegmentTimeline></SegmentTemplate>
<Representation id="a" bandwidth="1"/></AdaptationSet>
<AdaptationSet contentType="video"><SegmentTemplate media="https://c.com/$Number%0999999999d$.m4s"
 startNumber="1" duration="1" timescale="1"/><Representation id="v" bandwidth="1"/></AdaptationSet>
</Period></MPD>"""
        d = stream.parse_dash(mpd, "https://c.com/m.mpd")
        if d["audio"]:
            self.assertLessEqual(len(d["audio"][0]["segments"]), stream.MAX_SEGMENTS)
        for v in d["video"]:
            for s in v["segments"]:
                self.assertLess(len(s), 200)


class FileModeTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_download_list_is_private_from_the_first_byte(self):
        from flowdl.manager import DownloadManager
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "downloads.json")
            tmpfile = os.path.join(tmp, "downloads.tmp")
            with open(tmpfile, "w") as f:  # an old one left open to everyone
                f.write("x")
            os.chmod(tmpfile, 0o666)
            m = DownloadManager(db_path=db)
            try:
                m._last_saved = None
                m._save()
            finally:
                m.shutdown()
            self.assertEqual(stat.S_IMODE(os.stat(db).st_mode) & 0o077, 0)


class TorrentRemoveTests(unittest.TestCase):
    def test_only_files_inside_the_folder_are_removed(self):
        from flowdl import torrent
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "dest")
            os.makedirs(dest)
            os.symlink(tmp, os.path.join(dest, "link")) if os.name != "nt" else None
            files = [{"index": 0, "path": "t/a.bin"}, {"index": 1, "path": "../../etc/passwd"},
                     {"index": 2, "path": "link/fora.txt"}, {"index": 3, "path": ".."}]
            task = mock.Mock(dest_dir=dest, wanted=None, path=dest, _load_params=lambda: None)
            with mock.patch.object(torrent, "info_from_params", lambda _p: {"files": files}):
                out = torrent.TorrentTask.files_to_remove(task)
            root = os.path.realpath(dest)
            for p in out:
                self.assertTrue(os.path.realpath(p).startswith(root + os.sep), p)
            self.assertIn(os.path.join(dest, "t", "a.bin"), out)
            self.assertNotIn(os.path.join(dest, "link", "fora.txt"), out) if os.name != "nt" else None


if __name__ == "__main__":
    unittest.main()
