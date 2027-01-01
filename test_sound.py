"""Runs ./video-diff --sound on made-up speech-like recordings. Needs only Python and ffmpeg."""
import array
import json
import math
import random
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATE = 24000


def at(seconds):
    return round(seconds * RATE)


def voice(seconds, seed):
    """Buzzing syllables in random order with pauses, over faint noise. Every stretch is different."""
    rng = random.Random(seed)
    syllables = []
    for _ in range(40):
        size, pitch = at(rng.uniform(0.08, 0.3)), rng.uniform(90, 220)
        peaks = [rng.uniform(300, 3200) for _ in range(3)]
        tones = [(2 * math.pi * pitch * h / RATE, sum(math.exp(-((pitch * h - p) / 250) ** 2) for p in peaks)) for h in range(1, 20)]
        tones = [t for t in tones if t[1] > 0.1] or tones[:1]
        shape = [sum(a * math.sin(w * i) for w, a in tones) * (0.5 - 0.5 * math.cos(2 * math.pi * i / size)) for i in range(size)]
        top = max(map(abs, shape))
        syllables.append([v / top for v in shape])
    out = array.array("h")
    while len(out) < at(seconds):
        loud = rng.uniform(4000, 14000)
        out.extend(int(v * loud) for v in rng.choice(syllables))
        if rng.random() < 0.2:
            out.extend([0] * at(rng.uniform(0.2, 0.9)))
    hiss = [rng.randint(-20, 20) for _ in range(99991)]
    return array.array("h", (v + hiss[i % 99991] for i, v in enumerate(out[:at(seconds)])))


def times(samples, change):
    return array.array("h", (max(-32768, min(32767, int(v * change))) for v in samples))


class Sound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.dir)
        cls.talk = voice(40, 1)
        cls.other = voice(75, 2)
        cls.old = cls.save("old.wav", cls.talk)

    @classmethod
    def save(cls, name, samples, *how):
        path = cls.dir / name
        raw = cls.dir / "raw.wav" if how or path.suffix != ".wav" else path
        with wave.open(str(raw), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes(samples.tobytes())
        if raw != path:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, *map(str, how), path], check=True)
        return path

    def run_diff(self, old, new, *flags):
        return subprocess.run([HERE / "video-diff", "--sound", *flags, old, new], capture_output=True, text=True, timeout=120)

    def changes(self, new, old=None):
        out = self.run_diff(old or self.old, new, "--json")
        self.assertIn(out.returncode, (0, 1), out.stderr)
        report = json.loads(out.stdout)
        self.assertEqual(out.returncode, 1 if report["changes"] or report["only_bigger_changes"] else 0)
        self.assertEqual("sound", report["compared"])
        return report["changes"]

    def assertChanges(self, expected, changes):
        """Each expected change is a word, then where it starts and ends in the old recording and in the new one, in seconds."""
        self.assertEqual([e[0] for e in expected], [c["change"] for c in changes], changes)
        for (word, *spot), c in zip(expected, changes):
            for want, got in zip(spot, c["old_ms"] + c["new_ms"]):
                self.assertAlmostEqual(want, got / 1000, delta=0.06 + c["slack_ms"] / 1000, msg=f"{word}: {c}")
            if word in ("removed", "added"):
                side = 0 if word == "removed" else 2
                got = c["old_ms" if word == "removed" else "new_ms"]
                self.assertAlmostEqual(spot[side + 1] - spot[side], (got[1] - got[0]) / 1000, delta=0.002, msg=str(c))

    def test_the_same_recording_has_no_changes(self):
        out = self.run_diff(self.old, self.old)
        self.assertEqual((0, "no changes found\n", ""), (out.returncode, out.stdout, out.stderr))

    def test_encoding_again_has_no_changes(self):
        for name, *how in (("a.mp3", "-b:a", "64k"), ("a.m4a", "-b:a", "64k"), ("a.aac", "-b:a", "96k"), ("a.opus", "-b:a", "32k", "-ar", "48000"),
                           ("loud.mp3", "-af", "volume=-6dB"), ("tone.m4a", "-af", "highpass=f=90,treble=g=3"), ("stereo.wav", "-ac", "2", "-ar", "44100"),
                           ("squashed.mp3", "-af", "acompressor=threshold=-20dB:ratio=3:attack=10:release=200")):
            with self.subTest(name=name):
                self.assertEqual([], self.changes(self.save(name, self.talk, *how)))

    def test_a_cut_and_an_insert(self):
        cut = self.save("cut.mp3", self.talk[:at(12.3)] + self.talk[at(14.5):])
        self.assertChanges([("removed", 12.3, 14.5, 12.3, 12.3)], self.changes(cut))
        self.assertChanges([("added", 12.3, 12.3, 12.3, 14.5)], self.changes(self.old, cut))

    def test_lengths_between_steps_dont_throw_off_the_rest(self):
        # Cuts and inserts of whole video frames at 29.97 frames per second, none of them a whole number of 20 ms steps.
        frame = 1001 / 30000
        spots = [(5, "cut", 4), (11, "insert", 7), (17, "cut", 10), (22, "insert", 3), (28, "cut", 5), (34, "insert", 11)]
        new, done, expected = array.array("h"), 0, []
        for start, kind, frames in spots:
            old_at, size = round(start / frame) * frame, frames * frame
            new.extend(self.talk[done:at(old_at)])
            new_at = len(new) / RATE
            done = at(old_at)
            if kind == "cut":
                done = at(old_at + size)
                expected.append(("removed", old_at, old_at + size, new_at, new_at))
            else:
                new.extend(self.other[at(start):at(start) + at(size)])
                expected.append(("added", old_at, old_at, new_at, new_at + size))
        new.extend(self.talk[done:])
        self.assertChanges(expected, self.changes(self.save("frames.m4a", new)))

    def test_long_inserts(self):
        for size in (31.234, 74.321):
            with self.subTest(size=size):
                new = self.save("long.mp3", self.talk[:at(20)] + self.other[:at(size)] + self.talk[at(20):])
                self.assertChanges([("added", 20, 20, 20, 20 + size)], self.changes(new))
                self.assertChanges([("removed", 20, 20 + size, 20, 20)], self.changes(self.old, new))

    def test_a_level_change_isnt_a_cut(self):
        new = self.save("quiet.mp3", self.talk[:at(15)] + times(self.talk[at(15):at(19)], 0.4) + self.talk[at(19):])
        found = self.changes(new)
        self.assertEqual(["quieter"], [c["change"] for c in found], found)
        self.assertAlmostEqual(-8, found[0]["level_db"], delta=1)
        self.assertAlmostEqual(15, found[0]["old_ms"][0] / 1000, delta=0.5)
        self.assertAlmostEqual(19, found[0]["old_ms"][1] / 1000, delta=0.5)

    def test_a_mute_a_beep_and_a_swapped_word(self):
        new = self.talk[:]
        spot = self.loudest(0.3, 5, 9)
        new[at(spot):at(spot + 0.3)] = array.array("h", bytes(2 * at(0.3)))
        for i in range(at(0.12)):
            new[at(20) + i] = max(-32768, min(32767, new[at(20) + i] + int(6000 * math.sin(i * 2 * math.pi * 1000 / RATE))))
        new[at(30):at(31)] = self.other[at(30):at(31)]
        found = self.changes(self.save("edits.m4a", new))
        self.assertChanges([("muted", spot, spot + 0.3, spot, spot + 0.3), ("changed", 20, 20.12, 20, 20.12)], found[:2])
        self.assertEqual({"changed"}, {c["change"] for c in found[2:]})
        self.assertTrue(all(29.9 < c["new_ms"][0] / 1000 < 31.1 for c in found[2:]), found)

    def loudest(self, size, low, high):
        """A place where the voice doesn't pause."""
        spots = [low + i / 10 for i in range(int((high - low) * 10))]
        return max(spots, key=lambda s: min(sum(map(abs, self.talk[at(s + k * size / 6):at(s + (k + 1) * size / 6)])) for k in range(6)))

    def test_a_cut_in_a_pause_says_how_far_off_it_can_be(self):
        pause = array.array("h", [0] * at(2))
        old = self.save("pause.wav", self.talk[:at(10)] + pause + self.talk[at(10):])
        new = self.save("short_pause.wav", self.talk[:at(10)] + pause[:at(1.2)] + self.talk[at(10):])
        out = self.run_diff(old, new).stdout.splitlines()
        self.assertRegex(out[0], r"^removed  old 0:00:1\d\.\d{3} to 0:00:1\d\.\d{3} \(0\.80 seconds, give or take 1\.\d\d seconds\), cut is at 0:00:1\d\.\d{3} in new$")
        self.assertEqual("1 change", out[1])
        (cut,) = self.changes(new, old)
        start, end = cut["old_ms"]
        self.assertEqual(800, end - start)
        self.assertEqual([start, start], cut["new_ms"])
        self.assertGreaterEqual(start, 9950)
        self.assertLessEqual(end, 12050)
        self.assertAlmostEqual(1200, cut["slack_ms"], delta=100)

    def test_trimmed_ends(self):
        self.assertChanges([("removed", 0, 3.21, 0, 0), ("removed", 36.6, 40, 33.39, 33.39)], self.changes(self.save("trim.mp3", self.talk[at(3.21):at(36.6)])))

    def test_a_short_clip_is_found_in_the_whole_recording(self):
        clip = self.save("clip.mp3", self.talk[at(20):at(25)])
        self.assertChanges([("removed", 0, 20, 0, 0), ("removed", 25, 40, 5, 5)], self.changes(clip))

    def test_a_level_change_over_a_large_part(self):
        for start in (20, 27):
            new = self.save("half.mp3", self.talk[:at(start)] + times(self.talk[at(start):], 0.3))
            found = self.changes(new)
            self.assertEqual(["quieter"], [c["change"] for c in found], found)
            self.assertAlmostEqual(-10.5, found[0]["level_db"], delta=1)
            self.assertAlmostEqual(start, found[0]["old_ms"][0] / 1000, delta=0.5)
            self.assertAlmostEqual(40, found[0]["old_ms"][1] / 1000, delta=0.5)

    def test_a_compressor_that_favors_one_speaker_isnt_a_change(self):
        two = self.save("two.wav", self.talk + times(self.other[:at(40)], 0.25))
        self.assertEqual([], self.changes(self.save("two.mp3", self.talk + times(self.other[:at(40)], 0.25), "-af", "acompressor=threshold=-24dB:ratio=4:attack=5:release=120:makeup=3"), two))

    def test_not_looking_closely_isnt_a_clean_result(self):
        two = self.talk + times(self.other[:at(40)], 0.3)
        old = self.save("two.wav", two)
        new = self.save("leveled.mp3", two, "-af", "acompressor=threshold=-36dB:ratio=4:attack=300:release=3000")
        out = self.run_diff(old, new)
        self.assertEqual((1, "no big changes found\n"), (out.returncode, out.stdout))
        self.assertIn("only bigger changes", out.stderr)

    def test_a_click_is_listed(self):
        new, rng, spots = self.talk[:], random.Random(3), (4, 16.1, 28.9)
        for i in range(at(0.02)):
            for spot in spots:
                new[at(spot) + i] = max(-32768, min(32767, new[at(spot) + i] + rng.randint(-12000, 12000)))
        found = self.changes(self.save("clicks.mp3", new))
        self.assertEqual(3, len(found), found)
        for spot, change in zip(spots, found):
            self.assertAlmostEqual(spot, change["new_ms"][0] / 1000, delta=0.06)

    def test_sound_of_a_video(self):
        pictures = ["-f", "lavfi", "-i", "color=s=64x64:r=24:d=40", "-map", "0:a", "-map", "1:v"]
        video = self.save("talk.mp4", self.talk, *pictures)
        self.assertEqual([], self.changes(video))
        late = self.dir / "late.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:r=24:d=41", "-itsoffset", "0.5", "-i", self.old, "-c:a", "copy", late], check=True)
        found = self.changes(late)
        self.assertChanges([("added", 0, 0, 0, 0.5)], found)

    def test_silence_and_very_short_recordings(self):
        nothing = self.save("nothing.wav", array.array("h", [0] * at(2)))
        self.assertEqual([], self.changes(nothing, nothing))
        out = self.run_diff(nothing, nothing)
        self.assertEqual(("no changes found\n", ""), (out.stdout, out.stderr))
        for size in (0.02, 0.3, 1.1):
            with self.subTest(size=size):
                clip = self.save("clip.wav", self.talk[:at(size)])
                self.assertEqual([], self.changes(clip, clip))
                # A clip too short to place is one change over everything, so either way the missing part is covered.
                found = self.changes(clip)
                covered = sum(c["old_ms"][1] - c["old_ms"][0] for c in found)
                self.assertGreater(covered / 1000, 39.93 - size, found)

    def test_a_different_recording_isnt_the_same(self):
        for size in (40, 75):
            with self.subTest(size=size):
                found = self.changes(self.save("other.wav", self.other[:at(size)]))
                covered = sum(c["old_ms"][1] - c["old_ms"][0] for c in found)
                self.assertGreater(covered, 30000, found)

    def test_mistakes_are_explained(self):
        silent_film = self.dir / "film.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=64x64:r=24:d=1", silent_film], check=True)
        text = self.dir / "text.wav"
        text.write_text("not a recording")
        for path, words in ((silent_film, "found no sound"), (text, "couldn't read"), (self.dir / "missing.wav", "couldn't read")):
            with self.subTest(path=path.name):
                for pair in ((self.old, path), (path, self.old)):
                    out = self.run_diff(*pair)
                    self.assertEqual((2, ""), (out.returncode, out.stdout))
                    self.assertIn(words, out.stderr)


if __name__ == "__main__":
    unittest.main()
