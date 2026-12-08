"""The same file from several servers (mirrors): connections spread over them; a mirror with
another file, without pieces or refusing is dropped and the download still ends intact."""
import os
import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from flowdl.engine import DownloadTask, Status

DATA = os.urandom(24 * 1024 * 1024)


def server(kind):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        hits = 0
        bytes_sent = 0

        def log_message(self, *a):
            pass

        def do_GET(self):
            H.hits += 1
            data = DATA if kind != "other" else bytes(reversed(DATA[:1024])) + DATA[1024:]
            if kind == "refuse" and H.hits > 2:  # (the size check and the sample pass)
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if kind == "norange":
                m = None
            a = int(m.group(1)) if m else 0
            b = min(int(m.group(2)) if m and m.group(2) else len(data) - 1, len(data) - 1)
            self.send_response(206 if m else 200)
            if m:
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(b - a + 1))
            self.end_headers()
            try:
                for i in range(a, b + 1, 65536):
                    self.wfile.write(data[i:min(i + 65536, b + 1)])
                    H.bytes_sent += min(65536, b + 1 - i)
                    time.sleep(0.02)  # (each server ~3 MB/s per connection)
            except OSError:
                pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, H, f"http://127.0.0.1:{s.server_address[1]}/f.bin"


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.servers = []

    def tearDown(self):
        for s in self.servers:
            s.shutdown()

    def make(self, kind):
        s, h, url = server(kind)
        self.servers.append(s)
        return h, url

    def run_with(self, mirrors):
        task = DownloadTask(self.main_url, self.tmp.name, 8)
        task.mirrors = mirrors
        task.start()
        task.wait(60)
        self.assertEqual(task.status, Status.COMPLETED, task.error)
        with open(task.path, "rb") as f:
            self.assertEqual(f.read(), DATA)
        return task

    def test_connections_spread_over_good_mirrors(self):
        main, self.main_url = self.make("good")
        m1, u1 = self.make("good")
        m2, u2 = self.make("good")
        task = self.run_with([u1, u2])
        for h in (main, m1, m2):
            self.assertGreater(h.bytes_sent, 1024 * 1024)  # (each one sent a real share)
        self.assertEqual(task.mirrors, [u1, u2])

    def test_wrong_mirrors_are_dropped_and_the_file_is_intact(self):
        _main, self.main_url = self.make("good")
        _o, other = self.make("other")        # same size, other bytes (caught by the joins)
        _n, norange = self.make("norange")    # no pieces (caught when checked)
        r, refuse = self.make("refuse")       # answers the checks, then refuses
        task = self.run_with([other, norange, refuse])
        self.assertNotIn(other, task.mirrors)
        self.assertNotIn(norange, task.mirrors)
        if r.hits > 3:  # (used for the download, not only checked: then dropped)
            self.assertNotIn(refuse, task.mirrors)
        self.assertFalse(task.restarted_changed)  # (a bad mirror never restarts the download)

    def test_kept_in_the_list(self):
        task = DownloadTask("http://a.com/f.bin", self.tmp.name)
        task.mirrors = ["http://b.com/f.bin", "javascript:x"]
        again = DownloadTask.from_dict(task.to_dict())
        self.assertEqual(again.mirrors, ["http://b.com/f.bin"])


if __name__ == "__main__":
    unittest.main()
