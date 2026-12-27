"""A download that failed for lack of internet starts again by itself once the line is back."""
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from flowdl import manager as manager_mod
from flowdl.engine import is_network_failure
from flowdl.manager import DownloadManager
from flowdl.status import Status

DATA = os.urandom(300_000)


class Host(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/nao"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.end_headers()
        self.wfile.write(DATA)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait(fn, secs=15):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


class OnlineAgainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = DownloadManager(max_active=3, db_path=Path(self.tmp.name) / "db.json")
        self.m.keep_awake = False
        self.addCleanup(self.m.shutdown)
        p = mock.patch.object(manager_mod, "NET_PROBE_S", 0.2)
        p.start()
        self.addCleanup(p.stop)
        self.env = mock.patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_restarts_once_the_server_can_be_reached(self):
        port = free_port()
        task = self.m.add(f"http://127.0.0.1:{port}/f.bin", self.tmp.name, 2)
        self.assertTrue(wait(lambda: task.status == Status.ERROR, 120))  # (Windows retries a refused connection)
        self.assertTrue(task.network_failed, task.error)
        time.sleep(0.5)
        self.assertEqual(task.status, Status.ERROR)  # nobody there yet: it waits
        srv = ThreadingHTTPServer(("127.0.0.1", port), Host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertTrue(wait(lambda: task.status == Status.COMPLETED), task.status)
        with open(task.path, "rb") as f:
            self.assertEqual(f.read(), DATA)

    def test_a_server_answer_is_not_waited_for(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        task = self.m.add(f"http://127.0.0.1:{srv.server_port}/nao.bin", self.tmp.name, 2)
        self.assertTrue(wait(lambda: task.status == Status.ERROR, 120))  # (Windows retries a refused connection)
        self.assertFalse(task.network_failed)
        self.assertNotIn(task.id, self.m._net_waiting)

    def test_setting_off(self):
        self.m.retry_when_online = False
        task = self.m.add(f"http://127.0.0.1:{free_port()}/f.bin", self.tmp.name, 2)
        self.assertTrue(wait(lambda: task.status == Status.ERROR, 120))  # (Windows retries a refused connection)
        self.assertNotIn(task.id, self.m._net_waiting)

    def test_what_counts_as_the_network(self):
        self.assertTrue(is_network_failure(ConnectionResetError(10054, "x")))
        self.assertTrue(is_network_failure(socket.gaierror(11001, "getaddrinfo failed")))
        self.assertTrue(is_network_failure(OSError(10065, "unreachable host")))
        try:
            try:
                raise TimeoutError("timed out")
            except TimeoutError as exc:
                raise RuntimeError("Falha na conexão: timed out") from exc
        except RuntimeError as wrapped:
            self.assertTrue(is_network_failure(wrapped))
        self.assertFalse(is_network_failure(PermissionError(13, "denied")))
        self.assertFalse(is_network_failure(RuntimeError("HTTP 404")))


if __name__ == "__main__":
    unittest.main()
