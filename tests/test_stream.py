"""Video streams (HLS / DASH) downloaded without yt-dlp: the lists read right, the pieces joined
into a playable file. The real streams are made by ffmpeg (skipped without it)."""
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from flowdl import stream
from flowdl.engine import Status

HAVE_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class ParserTests(unittest.TestCase):
    def test_hls_master(self):
        text = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Português",LANGUAGE="pt",DEFAULT=YES,URI="audio/pt.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,CODECS="avc1.4d401e,mp4a.40.2",AUDIO="aud"
low/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080,AUDIO="aud"
https://cdn.exemplo.com/hi/index.m3u8
"""
        m = stream.parse_hls_master(text, "https://s.exemplo.com/v/master.m3u8")
        self.assertEqual([v["height"] for v in m["variants"]], [360, 1080])
        self.assertEqual(m["variants"][0]["url"], "https://s.exemplo.com/v/low/index.m3u8")
        self.assertEqual(m["audio"]["aud"][0]["url"], "https://s.exemplo.com/v/audio/pt.m3u8")

    def test_hls_media_keys_ranges_and_live(self):
        text = """#EXTM3U
#EXT-X-MEDIA-SEQUENCE:7
#EXT-X-MAP:URI="init.mp4",BYTERANGE="700@0"
#EXT-X-KEY:METHOD=AES-128,URI="k.key"
#EXTINF:4,
#EXT-X-BYTERANGE:1000@700
seg.mp4
#EXTINF:4,
#EXT-X-BYTERANGE:500
seg.mp4
#EXT-X-ENDLIST
"""
        m = stream.parse_hls_media(text, "https://s.com/a/b.m3u8")
        self.assertEqual(m["init"], {"url": "https://s.com/a/init.mp4", "range": (0, 699)})
        self.assertEqual([s["range"] for s in m["segments"]], [(700, 1699), (1700, 2199)])
        self.assertEqual([s["key"]["seq"] for s in m["segments"]], [7, 8])
        self.assertFalse(m["live"])
        self.assertTrue(stream.parse_hls_media("#EXTM3U\n#EXTINF:4,\na.ts\n", "https://s.com/")["live"])
        drm = stream.parse_hls_media('#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://x"\n#EXTINF:4,\na.ts\n'
                                     "#EXT-X-ENDLIST\n", "https://s.com/")
        self.assertTrue(drm["drm"])

    def test_dash_template_timeline_and_drm(self):
        mpd = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT8S">
<BaseURL>https://cdn.com/v/</BaseURL><Period>
<AdaptationSet contentType="video"><SegmentTemplate initialization="$RepresentationID$/init.mp4"
 media="$RepresentationID$/$Number%05d$.m4s" startNumber="1" timescale="1000" duration="4000"/>
<Representation id="v1" bandwidth="900000" height="720"/></AdaptationSet>
<AdaptationSet contentType="audio"><SegmentTemplate initialization="a/init.mp4" media="a/t$Time$.m4s">
<SegmentTimeline><S t="0" d="2000" r="2"/></SegmentTimeline></SegmentTemplate>
<Representation id="a1" bandwidth="128000"/></AdaptationSet>
<AdaptationSet contentType="video"><ContentProtection schemeIdUri="urn:uuid:edef8ba9"/>
<Representation id="v9" bandwidth="1"/></AdaptationSet>
</Period></MPD>"""
        d = stream.parse_dash(mpd, "https://site.com/m.mpd")
        v, a = d["video"][0], d["audio"][0]
        self.assertEqual(v["init"], "https://cdn.com/v/v1/init.mp4")
        self.assertEqual(v["segments"], ["https://cdn.com/v/v1/00001.m4s", "https://cdn.com/v/v1/00002.m4s"])
        self.assertEqual(a["segments"][-1], "https://cdn.com/v/a/t4000.m4s")
        self.assertTrue(d["drm"])
        self.assertEqual(len(d["video"]), 1)  # (the protected one left out)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg é necessário para fazer as transmissões de teste")
class RealStreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = tempfile.mkdtemp()
        src = os.path.join(cls.site, "src.mp4")
        ff = ["ffmpeg", "-loglevel", "error", "-y"]
        subprocess.run(ff + ["-f", "lavfi", "-i", "testsrc=size=640x360:rate=25", "-f", "lavfi", "-i", "sine",
                             "-t", "12", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src],
                       check=True)
        # HLS in MPEG-TS pieces, two qualities
        os.makedirs(os.path.join(cls.site, "ts"))
        subprocess.run(ff + ["-i", src, "-c", "copy", "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod",
                             os.path.join(cls.site, "ts", "index.m3u8")], check=True)
        with open(os.path.join(cls.site, "ts", "master.m3u8"), "w") as f:
            f.write("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360\nindex.m3u8\n"
                    "#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=320x180\nindex.m3u8\n")
        # HLS in fMP4 pieces
        os.makedirs(os.path.join(cls.site, "fmp4"))
        subprocess.run(ff + ["-i", src, "-c", "copy", "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod",
                             "-hls_segment_type", "fmp4", os.path.join(cls.site, "fmp4", "index.m3u8")], check=True)
        # HLS encrypted with AES-128
        os.makedirs(os.path.join(cls.site, "aes"))
        key = os.path.join(cls.site, "aes", "chave.key")
        with open(key, "wb") as f:
            f.write(os.urandom(16))
        info = os.path.join(cls.site, "keyinfo.txt")
        with open(info, "w") as f:
            f.write(f"chave.key\n{key}\n")
        subprocess.run(ff + ["-i", src, "-c", "copy", "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod",
                             "-hls_key_info_file", info, os.path.join(cls.site, "aes", "index.m3u8")], check=True)
        # DASH, video and audio apart
        os.makedirs(os.path.join(cls.site, "dash"))
        subprocess.run(ff + ["-i", src, "-map", "0:v", "-map", "0:a", "-c", "copy", "-f", "dash", "-seg_duration", "2",
                             os.path.join(cls.site, "dash", "m.mpd")], check=True)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=cls.site))
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shutil.rmtree(cls.site, True)

    def download(self, path, pick=0):
        opts = stream.options(self.base + path)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        task = stream.StreamTask(self.base + path, tmp, opts[pick], "filme", 4)
        task.start()
        task.wait(120)
        self.assertEqual(task.status, Status.COMPLETED, task.error)
        self.assertFalse(os.path.exists(task.work_dir))
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                                "-of", "csv=p=0", task.path], capture_output=True, text=True).stdout
        return opts, task, probe

    def test_hls_ts_with_qualities(self):
        opts, task, probe = self.download("/ts/master.m3u8")
        self.assertEqual([o["label"].split(" ")[0] for o in opts], ["360p", "180p"])
        self.assertTrue(task.path.endswith(".mp4"))  # (ffmpeg here: .ts turned into .mp4)
        self.assertIn("video", probe)
        self.assertIn("audio", probe)
        self.assertAlmostEqual(float(probe.strip().splitlines()[-1]), 12, delta=1)

    def test_hls_fmp4_needs_nothing_else(self):
        with unittest.mock.patch.object(stream, "find_ffmpeg", return_value=None):
            _o, task, probe = self.download("/fmp4/index.m3u8")
        self.assertTrue(task.path.endswith(".mp4"))
        self.assertIn("video", probe)

    def test_hls_aes128(self):
        _o, task, probe = self.download("/aes/index.m3u8")
        self.assertIn("video", probe)
        self.assertAlmostEqual(float(probe.strip().splitlines()[-1]), 12, delta=1)

    def test_dash_video_and_audio_joined(self):
        opts, task, probe = self.download("/dash/m.mpd")
        self.assertIn("só áudio", [o["label"] for o in opts])
        self.assertIn("video", probe)
        self.assertIn("audio", probe)

    def test_encrypted_without_ffmpeg_says_how(self):
        with unittest.mock.patch.object(stream, "find_ffmpeg", return_value=None):
            opts = stream.options(self.base + "/aes/index.m3u8")
            tmp = tempfile.mkdtemp()
            task = stream.StreamTask(self.base + "/aes/index.m3u8", tmp, opts[0], "x", 2)
            task.start()
            task.wait(60)
        self.assertEqual(task.status, Status.ERROR)
        self.assertIn("ffmpeg", task.error)

    def test_pause_resume_keeps_pieces(self):
        opts = stream.options(self.base + "/ts/index.m3u8")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        task = stream.StreamTask(self.base + "/ts/index.m3u8", tmp, opts[0], "pausa", 1)
        task.limiter.rate = 100_000
        task.start()
        time.sleep(1.5)
        task.pause()
        task.wait(10)
        self.assertEqual(task.status, Status.PAUSED)
        done = task.pieces_done
        again = stream.StreamTask.from_dict(task.to_dict())
        again.start()
        again.wait(60)
        self.assertEqual(again.status, Status.COMPLETED, again.error)
        self.assertGreaterEqual(again.pieces_total, done)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
