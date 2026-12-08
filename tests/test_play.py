"""Watch while it downloads: pieces in order, the end early, and a player reading any range
as soon as those bytes are here."""
import os
import re
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from flowdl import mirror
from flowdl.engine import MEDIA_TAIL, DownloadTask, Status

DATA = os.urandom(45 * 1024 * 1024)


class Slow(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        a = int(m.group(1)) if m else 0
        b = min(int(m.group(2)) if m and m.group(2) else len(DATA) - 1, len(DATA) - 1)
        self.send_response(206 if m else 200)
        if m:
            self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        self.end_headers()
        try:
            for i in range(a, b + 1, 65536):
                self.wfile.write(DATA[i:min(i + 65536, b + 1)])
                time.sleep(0.01)  # (~6 MB/s per connection)
        except OSError:
            pass


def ask(task, rng):
    a, b = socket.socketpair()
    try:
        t = threading.Thread(target=mirror.serve_play, args=(a, task, {"range": rng}, lambda: True), daemon=True)
        t.start()
        b.settimeout(30)
        out = b""
        while chunk := b.recv(1 << 20):
            out += chunk
        head, _, body = out.partition(b"\r\n\r\n")
        return head.decode(), body
    finally:
        b.close()


class PlayTests(unittest.TestCase):
    def test_start_and_end_given_long_before_the_download_ends(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        try:
            task = DownloadTask(f"http://127.0.0.1:{server.server_address[1]}/filme.mp4", tmp.name, 4)
            task.sequential = True
            task.start()
            for _ in range(200):
                if task.segments:
                    break
                time.sleep(0.05)
            ends = [(s.start, s.end) for s in task.segments]
            self.assertEqual(ends[-1], (len(DATA) - MEDIA_TAIL, len(DATA) - 1))  # (the end, early)
            n = len(DATA)
            head, body = ask(task, f"bytes={n - 1000}-{n - 1}")  # what a player reads first
            self.assertIn("206", head.splitlines()[0])
            self.assertIn("Content-Type: video/mp4", head)
            self.assertEqual(body, DATA[-1000:])
            head, body = ask(task, "bytes=0-2097151")
            self.assertEqual(body, DATA[:2 * 1024 * 1024])
            self.assertTrue(task.is_running(), "it should still be downloading (the test is meant to be early)")
            task.wait(60)
            self.assertEqual(task.status, Status.COMPLETED, task.error)
            with open(task.path, "rb") as f:
                self.assertEqual(f.read(), DATA)
            self.assertTrue(DownloadTask.from_dict(task.to_dict()).sequential)
        finally:
            server.shutdown()
            tmp.cleanup()

    def test_available_from(self):
        task = DownloadTask("http://a.com/x.mp4", ".", 2)
        task.size, task.resumable = 100, True
        from flowdl.engine import Segment
        task.segments = [Segment(0, 49, 30), Segment(50, 89, 90), Segment(90, 99, 95)]
        self.assertEqual(task.available_from(0), 30)
        self.assertEqual(task.available_from(30), 0)
        self.assertEqual(task.available_from(60), 35)  # (50-89 complete, then 90-94)
        self.assertEqual(task.available_from(95), 0)


if __name__ == "__main__":
    unittest.main()
