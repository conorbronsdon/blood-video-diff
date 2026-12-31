"""Runs ./video-diff on small videos made with ffmpeg."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Moving stripes over a drifting gradient: every frame is different, like real footage.
SOURCE = "testsrc2=s=640x360:r=24:d=8"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


class Media(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.dir)
        cls.old = cls.make("old.mp4", "null", crf=18)

    @classmethod
    def make(cls, name, edit, crf=30, source=SOURCE):
        path = cls.dir / name
        ffmpeg("-f", "lavfi", "-i", source, "-vf", edit, "-c:v", "libx264", "-preset", "ultrafast", "-crf", crf, path)
        return path

    def diff(self, old, new, *flags, cwd=None):
        return subprocess.run([HERE / "video-diff", *flags, old, new], capture_output=True, text=True, timeout=60, cwd=cwd)

    def changes(self, new, old=None):
        out = self.diff(old or self.old, new, "--json")
        self.assertIn(out.returncode, (0, 1), out.stderr)
        report = json.loads(out.stdout)
        self.assertEqual(out.returncode, 1 if report["changes"] else 0)
        return [(c["change"], c["old_frames"], c["new_frames"], c.get("area_percent", {}).get("place")) for c in report["changes"]]

    def test_a_smaller_file_of_the_same_video_has_no_changes(self):
        self.assertEqual([], self.changes(self.make("same.mp4", "null", crf=36)))

    def test_another_size_of_the_same_video_has_no_changes(self):
        self.assertEqual([], self.changes(self.make("small.mp4", "scale=480:270", crf=24)))

    def test_cut_and_insert(self):
        cut = self.make("cut.mp4", "select='not(between(n,60,71))',setpts=N/24/TB")
        self.assertEqual([("removed", [60, 72], [60, 60], None)], self.changes(cut))
        self.assertEqual([("added", [60, 60], [60, 72], None)], self.changes(self.old, cut))

    def test_label_one_frame_flash_and_text(self):
        new = self.make("label.mp4", "drawbox=x=20:y=310:w=160:h=30:color=white:t=fill:enable='between(n,40,59)',"
                                     "drawbox=color=black:t=fill:enable='eq(n,100)'")
        self.assertEqual([("changed", [40, 60], [40, 60], "bottom left"), ("changed", [100, 101], [100, 101], "whole picture")], self.changes(new))
        out = self.diff(self.old, new)
        self.assertEqual("changed  new 0:00:01.666 to 0:00:02.500 (20 frames), bottom left, old 0:00:01.666 to 0:00:02.500",
                         out.stdout.splitlines()[0])
        self.assertEqual("2 changes", out.stdout.splitlines()[-1])

    def test_a_different_video_isnt_the_same(self):
        self.assertNotEqual([], self.changes(self.make("other.mp4", "null", source="mandelbrot=s=320x180:r=24,trim=duration=3")))

    def test_another_frame_rate_is_noted(self):
        new = self.make("fast.mp4", "fps=30")
        self.assertIn("frame rates differ", self.diff(self.old, new).stderr)

    def test_odd_names(self):
        for name in ("-dash.mp4", "a b.mp4", "concat:x|y.mp4", "50%d.mp4"):
            shutil.copy(self.old, self.dir / name)
            with self.subTest(name=name):
                out = self.diff("old.mp4", "./" + name, cwd=self.dir)
                self.assertEqual((0, "no changes found\n"), (out.returncode, out.stdout), out.stderr)
        self.assertEqual(0, self.diff("--", "-dash.mp4", "old.mp4", cwd=self.dir).returncode)

    def test_mistakes_are_explained(self):
        sound = self.dir / "sound.m4a"
        ffmpeg("-f", "lavfi", "-i", "sine=d=1", sound)
        text = self.dir / "text.mp4"
        text.write_text("not a video")
        cut_off = self.dir / "cut_off.mp4"
        cut_off.write_bytes(self.old.read_bytes()[:20000])
        playlist = self.dir / "list.m3u8"
        playlist.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n")
        for path, words in ((sound, "found no video"), (text, "couldn't read"), (cut_off, "couldn't read"), (playlist, "couldn't read"),
                            (self.dir / "missing.mp4", "couldn't read")):
            with self.subTest(path=path.name):
                for pair in ((self.old, path), (path, self.old)):
                    out = self.diff(*pair)
                    self.assertEqual((2, ""), (out.returncode, out.stdout))
                    self.assertIn(words, out.stderr)

    def test_usage(self):
        run = lambda *a, **k: subprocess.run([HERE / "video-diff", *a], capture_output=True, text=True, **k)
        self.assertEqual(0, run("--help").returncode)
        self.assertEqual(2, run().returncode)
        self.assertIn("unknown option", run("--nope").stderr)
        self.assertIn("can't run ffprobe", run("a", "b", env={"PATH": "/nowhere"}).stderr)


if __name__ == "__main__":
    unittest.main()
