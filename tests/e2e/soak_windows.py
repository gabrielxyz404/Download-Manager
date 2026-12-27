"""Long run on Windows (CI, ~15 min): many downloads through the real manager, with pauses,
resumes, a server that drops connections now and then and one that stalls. Problems that only
show over time: files left open (Windows then cannot rename or delete them), threads that
never end, memory that keeps growing, downloads that never finish.

    python tests/e2e/soak_windows.py [minutes]
"""
import gc
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from flowdl.manager import DownloadManager  # noqa: E402
from flowdl.status import Status  # noqa: E402

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 15
DATA = os.urandom(12 * 1024 * 1024)
rng = random.Random(7)


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        size = len(DATA) if "/grande" in self.path else 3 * 1024 * 1024
        a = int(m.group(1)) if m else 0
        b = min(int(m.group(2)) if m and m.group(2) else size - 1, size - 1)
        self.send_response(206 if m else 200)
        if m:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        self.end_headers()
        try:
            for i in range(a, b + 1, 65536):
                if "/cai" in self.path and rng.random() < 0.01:
                    return  # (the connection drops)
                if "/para" in self.path and rng.random() < 0.002:
                    time.sleep(8)  # (the server stalls for a while)
                self.wfile.write(DATA[i:min(i + 65536, b + 1)])
                time.sleep(0.002)
        except OSError:
            pass


def memory_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 1e6
    except ImportError:
        return 0.0


def handles() -> int:
    try:
        import psutil
        p = psutil.Process()
        return p.num_handles() if os.name == "nt" else p.num_fds()
    except (ImportError, AttributeError):
        return 0


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    work = tempfile.mkdtemp()
    mgr = DownloadManager(max_active=6, db_path=os.path.join(work, "db.json"))
    mgr.keep_awake = False
    end = time.monotonic() + MINUTES * 60
    done = failed = rounds = 0
    first_mem = first_handles = None
    problems = []
    while time.monotonic() < end:
        rounds += 1
        kinds = ["normal", "grande", "cai", "para"]
        tasks = [mgr.add(f"{base}/{rng.choice(kinds)}/r{rounds}_{i}.bin", work, rng.choice([1, 4, 8]))
                 for i in range(12)]
        # pause and resume some of them in the middle
        time.sleep(1.5)
        paused = rng.sample(tasks, 4)
        for t in paused:
            mgr.pause(t)
        time.sleep(0.5)
        for t in paused:  # (also one still stopping: the resume waits for it, as for a user)
            mgr.resume(t)
        limit = time.monotonic() + 180
        while time.monotonic() < limit and not all(t.status in (Status.COMPLETED, Status.ERROR) for t in tasks):
            mgr.tick()
            time.sleep(0.2)
        for t in tasks:
            if t.status == Status.COMPLETED:
                size = len(DATA) if "/grande/" in t.url else 3 * 1024 * 1024
                with open(t.path, "rb") as f:
                    if f.read() != DATA[:size]:
                        problems.append(f"ficheiro errado: {t.filename}")
                done += 1
                os.remove(t.path)  # (Windows: fails if anything still holds it open)
            else:
                failed += 1
                problems.append(f"não terminou: {t.filename} {t.status} {t.error}")
        for t in tasks:
            mgr.remove(t)
        leftovers = [n for n in os.listdir(work) if n.endswith(".part")]
        if leftovers:
            problems.append(f"ficheiros temporários deixados: {leftovers[:3]}")
        gc.collect()
        mem, h, threads = memory_mb(), handles(), threading.active_count()
        if first_mem is None and rounds == 2:
            first_mem, first_handles = mem, h
        print(f"volta {rounds}: {done} terminados, {failed} falhados, {mem:.0f} MB, {h} handles, {threads} threads",
              flush=True)
        if threads > 40:
            problems.append(f"threads a acumular: {threads}")
    srv.shutdown()
    shutil.rmtree(work, True)
    if first_mem and memory_mb() > first_mem + 80:
        problems.append(f"memória a crescer: {first_mem:.0f} -> {memory_mb():.0f} MB")
    if first_handles and handles() > first_handles + 200:
        problems.append(f"handles a acumular: {first_handles} -> {handles()}")
    print(f"FIM: {rounds} voltas, {done} terminados, {failed} falhados")
    for p in sorted(set(problems)):
        print("PROBLEMA:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
