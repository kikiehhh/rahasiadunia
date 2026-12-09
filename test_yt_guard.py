import os, subprocess, tempfile, unittest, shutil, json
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["YT_GUARD_LOCAL"] = str(Path(_tmp) / "state.json")
os.environ.pop("GITHUB_TOKEN", None); os.environ.pop("GH_TOKEN", None)
import yt_guard as G  # noqa: E402
G.LOCAL_FILE = Path(os.environ["YT_GUARD_LOCAL"])

HAVE_FF = bool(shutil.which("ffmpeg"))


def mkvideo(path, freq, color, dur=40, am=0.0):
    # tone sweep with per-video melody so audio envelopes differ
    af = f"sine=frequency={freq}:duration={dur}"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x240:d={dur}",
                    "-f", "lavfi", "-i", af, "-shortest", "-pix_fmt", "yuv420p", str(path)], check=True)


class T(unittest.TestCase):
    def setUp(self):
        G.LOCAL_FILE.write_text(json.dumps({"version": 1, "uploads": []}))

    def rec(self, ch, kind, vid, title, desc, tags=(), fp=None):
        pre = G.Preflight(True, ch, kind, title, desc, list(tags), fp or {})
        G.record(pre, vid)

    def test_title_near_duplicate_gets_varied(self):
        self.rec("rosa", "long", "a1", "7 Gua yang Menyimpan Dunia di Bawah Tanah", "x " * 80)
        pre = G.preflight("rosa", "long", None, "7 Gua yang Menyimpan Dunia di Bawah Tanah!", "y " * 80,
                          variants=["Isi Bumi yang Jarang Dilihat Manusia"], check_video=False)
        self.assertTrue(pre.ok)
        self.assertEqual(pre.title, "Isi Bumi yang Jarang Dilihat Manusia")

    def test_title_without_variant_is_differentiated(self):
        self.rec("rosa", "long", "a1", "Nyanyi Bareng Loki: Pagi Ceria", "z")
        pre = G.preflight("rosa", "long", None, "Nyanyi Bareng Loki: Pagi Ceria", "z", summary="Lagu tentang matahari terbit",
                          check_video=False)
        self.assertNotEqual(G.norm_title(pre.title), G.norm_title("Nyanyi Bareng Loki: Pagi Ceria"))
        self.assertLessEqual(len(pre.title), 100)

    def test_thin_description_gets_summary(self):
        pre = G.preflight("pararel", "long", None, "Judul A", "Pendek", summary="Bayu nekat uji nyali di bioskop tua " * 4,
                          check_video=False)
        self.assertIn("bioskop tua", pre.description)

    def test_cap(self):
        for i in range(2):
            self.rec("pararel", "long", f"v{i}", f"Judul unik nomor {i} tentang hal berbeda {i*7}", "d" * 150)
        pre = G.preflight("pararel", "long", None, "Judul ketiga lain sama sekali", "d" * 150, check_video=False)
        self.assertFalse(pre.ok)
        self.assertIn("batas harian", pre.reasons[0])
        # a Short is still allowed (separate lane) until the total cap
        self.assertTrue(G.preflight("pararel", "short", None, "Short lain", "d" * 150, check_video=False).ok)

    def test_tags_rotate_when_identical(self):
        tags = [f"t{i}" for i in range(20)]
        self.rec("rosa", "long", "a", "Judul satu", "d" * 150, tags)
        out = G.vary_tags(tags, [tags], "seed")
        self.assertNotEqual(out, tags)
        self.assertEqual(out[:6], tags[:6])

    def test_synthetic(self):
        self.assertTrue(G.synthetic_status({"privacyStatus": "public"})["containsSyntheticMedia"])

    @unittest.skipUnless(HAVE_FF, "ffmpeg missing")
    def test_video_duplicate_and_cross_channel(self):
        d = Path(_tmp)
        a, b, re_ = d / "a.mp4", d / "b.mp4", d / "a_re.mp4"
        mkvideo(a, 440, "red"); mkvideo(b, 880, "blue")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-b:v", "200k", "-b:a", "64k", str(re_)], check=True)
        p1 = G.preflight("rosa", "long", a, "Satu", "d" * 150)
        self.assertTrue(p1.ok); G.record(p1, "k1")
        # same video again on another channel -> blocked (exact sha)
        p2 = G.preflight("rosa", "long", a, "Dua beda", "e" * 150)
        self.assertFalse(p2.ok); self.assertIn("duplikat", p2.reasons[0])
        # re-encoded copy -> near duplicate blocked
        p3 = G.preflight("pararel", "long", re_, "Tiga beda", "f" * 150)
        self.assertFalse(p3.ok, p3.reasons)
        # genuinely different video passes
        p4 = G.preflight("rosa", "long", b, "Empat beda", "g" * 150)
        self.assertTrue(p4.ok, p4.reasons)


if __name__ == "__main__":
    unittest.main()
