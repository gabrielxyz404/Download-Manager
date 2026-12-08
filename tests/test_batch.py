"""Several links at once (patterns), queue order, speed modes and the report."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flowdl.batch import MAX_LINKS, expand, links_in
from flowdl.limiter import GLOBAL_LIMITER
from flowdl.manager import DownloadManager
from flowdl.settings import Settings
from flowdl.status import Status


class PatternTests(unittest.TestCase):
    def test_numbers_letters_and_several_patterns(self):
        self.assertEqual(expand("http://a.com/img[08-10].jpg"),
                         ["http://a.com/img08.jpg", "http://a.com/img09.jpg", "http://a.com/img10.jpg"])
        self.assertEqual(expand("http://a.com/p[a-c].zip")[-1], "http://a.com/pc.zip")
        self.assertEqual(expand("http://a.com/P[A-B].zip"), ["http://a.com/PA.zip", "http://a.com/PB.zip"])
        self.assertEqual(len(expand("http://a.com/[2024-2026]/[01-12].pdf")), 36)
        self.assertEqual(expand("http://a.com/x[3-1]"), ["http://a.com/x3", "http://a.com/x2", "http://a.com/x1"])
        self.assertEqual(expand("http://a.com/sem.zip"), ["http://a.com/sem.zip"])

    def test_links_among_text(self):
        text = "veja https://a.com/f.zip, e (https://b.com/g.pdf).\nftp://c.com/x.iso\nhttps://a.com/f.zip"
        self.assertEqual(links_in(text), (["https://a.com/f.zip", "https://b.com/g.pdf", "ftp://c.com/x.iso"], False))
        self.assertEqual(links_in("nada aqui"), ([], False))

    def test_a_huge_pattern_is_cut(self):
        links, cut = links_in("https://a.com/[1-99999999].bin")
        self.assertEqual((len(links), cut), (MAX_LINKS, True))


class FakeTask:
    def __init__(self, i):
        self.id, self.status, self.path, self.queue_id = f"t{i}", Status.PAUSED, None, "main"

    def is_running(self):
        return False

    def to_dict(self):
        return {"id": self.id}


class OrderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m = DownloadManager(db_path=Path(tmp.name) / "db.json")
        self.m.save = lambda: None
        self.m.tasks = [FakeTask(i) for i in range(5)]

    def order(self):
        return "".join(t.id[1:] for t in self.m.tasks)

    def test_moves(self):
        t = self.m.tasks
        self.m.reorder([t[2]], "up")
        self.assertEqual(self.order(), "02134")
        self.m.reorder([t[2]], "top")
        self.assertEqual(self.order(), "20134")
        self.m.reorder([t[2]], "bottom")
        self.assertEqual(self.order(), "01342")
        self.m.reorder([t[1], t[3]], "top")  # (several together, in their order)
        self.assertEqual(self.order(), "13042")
        self.m.reorder([t[2]], t[0])  # (dragged just before another)
        self.assertEqual(self.order(), "13204")
        self.m.reorder([t[1]], "up")  # (already first: stays)
        self.assertEqual(self.order(), "13204")

    def test_the_first_waiting_one_starts_first(self):
        started = []
        for t in self.m.tasks:
            t.status = Status.QUEUED
            t.start = lambda t=t: (started.append(t.id), setattr(t, "status", Status.DOWNLOADING))
        self.m.max_active = 1
        self.m.reorder([self.m.tasks[4]], "top")
        self.assertEqual(started, ["t4"])


class SpeedModeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"APPDATA": tmp.name, "XDG_CONFIG_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        rate = GLOBAL_LIMITER.rate
        self.addCleanup(lambda: setattr(GLOBAL_LIMITER, "rate", rate))
        self.tmp = tmp.name

    def service(self, **settings):
        from flowdl.service import Service
        st = Settings()
        for k, v in settings.items():
            setattr(st, k, v)
        m = DownloadManager(db_path=Path(self.tmp) / "db.json")
        return Service(st, m, port=0), m

    def test_modes(self):
        svc, m = self.service(global_limit_kb=800, low_limit_kb=300, low_connections=2, speed_mode="max")
        self.assertEqual(GLOBAL_LIMITER.rate, 0)
        svc.tray_action("mode_low")
        self.assertEqual((GLOBAL_LIMITER.rate, m.mode_connections), (300 * 1024, 2))
        t = m.add("http://127.0.0.1:1/f.bin", self.tmp, 8, start=False)
        self.assertEqual(t.connections, 2)  # (Baixa: few connections)
        svc.tray_action("mode_normal")
        self.assertEqual((GLOBAL_LIMITER.rate, m.mode_connections), (800 * 1024, None))
        self.assertEqual(svc.tray_menu_state()["mode"], "normal")
        svc.tray_action("mode_max")
        self.assertEqual(GLOBAL_LIMITER.rate, 0)
        self.assertEqual(Settings().speed_mode, "max")  # (saved)

    def test_older_settings_become_a_mode(self):
        import json
        p = Path(self.tmp) / "FlowDownloads"
        p.mkdir(parents=True, exist_ok=True)
        (p / "settings.json").write_text(json.dumps({"global_limit_kb": 500, "limit_on": True}))
        self.assertEqual(Settings().speed_mode, "normal")
        (p / "settings.json").write_text(json.dumps({"global_limit_kb": 500, "limit_on": False}))
        self.assertEqual(Settings().speed_mode, "max")


class ReportTests(SpeedModeTests):
    def test_report_has_what_helps_and_nothing_secret(self):
        from flowdl import vault
        svc, m = self.service(proxy_mode="socks5", proxy_pass=vault.protect("s3gredo-proxy"))
        ok = m.add("https://ana:s3gredo@cdn.exemplo.com/pasta/ficheiro.zip?token=abc123", self.tmp, 4,
                   start=False, headers={"Cookie": "sessao=xyz789"})
        ok.status, ok.error = Status.ERROR, "HTTP 403: Forbidden"
        text = svc.report()
        self.assertIn("cdn.exemplo.com", text)
        self.assertIn("HTTP 403", text)
        self.assertIn("diagnóstico", text)
        self.assertIn("speed_mode", text)
        for secret in ("s3gredo", "abc123", "xyz789", "/pasta/"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
