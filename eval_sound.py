"""Measures `video-diff --sound` on recordings with random edits. Not part of verify.sh, because it takes several minutes.

    python3 eval_sound.py tuning 1 12          # set, first seed, how many pairs
    python3 eval_sound.py held-out 9001 24
    python3 eval_sound.py unedited 5001 24
    python3 eval_sound.py between-steps 9501 12
    python3 eval_sound.py held-out 9900 1 --minutes 60

Speech comes from FFmpeg's flite voices, so FFmpeg needs libflite. The tuning and held-out sets use different voices,
words, music and encoders. In between-steps every edit starts and ends on a video frame at 24, 25, 29.97 or 30 frames per
second, which is mostly not a whole number of the 20 ms steps the search takes, and one file gets many of them, with
inserts just over 30 seconds and up to 120. Thresholds may only be changed while looking at the tuning set and unedited pairs below seed 5000.

An edit counts as found if a line of the right kind starts within 0.25 s of it, plus any "give or take". The length of a
cut or insert must be right to 0.1 s, and any other change must overlap the edit and reach at most 0.5 s past it.
"Wrong kind" is a line in the right place with another name. Any line that is nowhere near an edit is a false flag.
"""
import argparse
import array
import json
import math
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATE = 24000
NEAR = 0.25
KIND = {"cut": "removed", "insert": "added", "mute": "muted", "louder": "louder", "quieter": "quieter", "noise": "changed", "replace": "changed", "music": "changed"}
SETS = {
    "tuning": {
        "voices": ("kal16", "rms"), "roots": (110.0, 130.8),
        "encoders": (("wav", "pcm_s16le", 0), ("mp3", "libmp3lame", 128), ("mp3", "libmp3lame", 64), ("m4a", "aac", 96), ("opus", "libopus", 48)),
        "sound": ("anull", "anull", "volume=-5dB", "highpass=f=90", "acompressor=threshold=-20dB:ratio=3:attack=10:release=200:makeup=2"),
    },
    "held-out": {
        "voices": ("awb", "slt"), "roots": (98.0, 146.8, 164.8),
        "encoders": (("flac", "flac", 0), ("mp3", "libmp3lame", 96), ("mp3", "libmp3lame", 80), ("aac", "aac", 72), ("m4a", "aac", 128), ("opus", "libopus", 32), ("ogg", "libvorbis", 64)),
        "sound": ("anull", "anull", "volume=4dB", "highpass=f=70,treble=g=3", "acompressor=threshold=-24dB:ratio=4:attack=5:release=120:makeup=3"),
    },
}
SETS["between-steps"] = SETS["held-out"]
SETS["unedited"] = {k: SETS["tuning"][k] + SETS["held-out"][k] for k in SETS["tuning"]}
SETS["unedited"]["sound"] += ("loudnorm=I=-16", "dynaudnorm")
SYLLABLES = [a + b for a in "b d f g k l m n p r s t v sh ch th st br".split() for b in ("a", "ee", "o", "oo", "ay", "en", "ar", "il")]


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def read(path, *filters):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), *filters, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                         check=True, capture_output=True).stdout
    return array.array("h", raw[:len(raw) // 2 * 2])


def write(path, samples, sound, codec, kbps):
    rate = ["-b:a", f"{kbps}k"] if kbps else []
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-af", sound, "-ar", "48000", "-c:a", codec, *rate, str(path)],
                   check=True, input=samples.tobytes())


def speech(rng, tmp, voice, seconds):
    """New words every time, with pauses of different lengths."""
    out = array.array("h")
    while len(out) < seconds * RATE:
        words = []
        for _ in range(220):
            word = "".join(rng.choice(SYLLABLES) for _ in range(rng.choice((1, 2, 2, 3))))
            words.append(word + rng.choice(("", "", "", "", "", "", ",", ".")))
        text = tmp / "words.txt"
        text.write_text(" ".join(words))
        out.extend(read_flite(text, voice))
        out.extend(array.array("h", bytes(2 * int(rng.uniform(0.2, 1.5) * RATE))))
    return out[:int(seconds * RATE)]


def read_flite(text, voice):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"flite=textfile={text}:voice={voice}", "-af", "volume=-4dB",
                          "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return array.array("h", raw)


def music(rng, root, seconds):
    """A loop of plucked chords, the kind of bed that repeats under an intro."""
    beat = int(rng.uniform(0.35, 0.6) * RATE)
    loop = [0.0] * (beat * 32)
    for step in range(32):
        note = root * 2 ** (rng.choice((0, 3, 5, 7, 10, 12, 15, 19)) / 12)
        for part, loud in ((1, 1.0), (2, 0.4), (3, 0.2)):
            turn = 2 * math.pi * note * part / RATE
            for i in range(min(beat * 3, len(loop))):
                loop[(step * beat + i) % len(loop)] += loud * math.exp(-i / RATE * 3) * math.sin(turn * i)
    top = max(map(abs, loop))
    one = array.array("h", (int(v / top * 9000) for v in loop))
    return (one * (int(seconds * RATE) // len(one) + 1))[:int(seconds * RATE)]


def clip(v):
    return max(-32768, min(32767, int(v)))


def mix(tmp, tracks):
    """Adds tracks together with ffmpeg, plus a little room noise."""
    args, names = [], ""
    for i, (samples, gain) in enumerate(tracks):
        path = tmp / f"track{i}.raw"
        path.write_bytes(samples.tobytes())
        args += ["-f", "s16le", "-ar", RATE, "-ac", "1", "-i", path]
        names += f"[{i}]volume={gain}[t{i}];"
    graph = names + "".join(f"[t{i}]" for i in range(len(tracks))) + f"amix=inputs={len(tracks)}:normalize=0:duration=first[m];anoisesrc=a=0.0012:r={RATE}:c=pink:s=7[n];[m][n]amix=inputs=2:normalize=0:duration=first"
    out = tmp / "mix.raw"
    ffmpeg(*args, "-filter_complex", graph, "-ac", "1", "-ar", RATE, "-f", "s16le", out)
    return array.array("h", out.read_bytes())


def rms(samples):
    return math.sqrt(sum(v * v for v in samples[::3]) / max(1, len(samples[::3])))


def pick_edit(rng, kind):
    """How long the edit is, in seconds. Many are short, because those are the hard ones."""
    log = lambda low, high: math.exp(rng.uniform(math.log(low), math.log(high)))
    return {"cut": log(0.08, 40), "insert": log(0.08, 120), "mute": log(0.08, 4), "louder": log(0.4, 15), "quieter": log(0.4, 15),
            "music": rng.uniform(6, 30), "noise": log(0.08, 1.5), "replace": log(0.12, 5)}[kind]


def noise(rng, count, loud):
    shape = rng.choice(("knock", "beep", "hiss"))
    pitch = {"knock": rng.uniform(80, 200), "beep": rng.uniform(500, 2500), "hiss": 0}[shape]
    out = []
    for i in range(count):
        fade = math.exp(-i / RATE * 25) if shape == "knock" else min(1, i / 240, (count - i) / 240)
        wave = rng.uniform(-1, 1) if shape == "hiss" else math.sin(2 * math.pi * pitch * i / RATE)
        out.append(wave * fade * loud * 1.7)
    return shape, out


def frame_edit(rng, kind, length, at, fps):
    """The same edit, moved to the nearest video frames. Inserts are short, just over 30 seconds, or 1 to 2 minutes."""
    if kind == "insert":
        length = rng.choice((rng.uniform(0.08, 2), rng.uniform(30.02, 36), rng.uniform(60, 120)))
    return max(1, round(length * fps)) / fps, round(at * fps) / fps


def edit(rng, old, spare, count, beds=None, fps=None):
    """Returns the new version and what was done to it. Edits are at least 3 seconds apart."""
    total = len(old) / RATE
    edits, taken = [], []
    level = rms(old)
    for _ in range(count * 40):
        if len(edits) == count:
            break
        kind = rng.choice(list(KIND))
        length = pick_edit(rng, kind)
        if kind != "insert":
            length = min(length, total / 6)
        at = rng.uniform(1, total - (0 if kind == "insert" else length) - 1.1)
        if fps:
            length, at = frame_edit(rng, kind, length, at, fps)
        span = 0 if kind == "insert" else length
        if kind == "music" and not (beds and any(beds[0][int(at * RATE):int((at + 1) * RATE)]) and any(beds[0][int((at + length - 1) * RATE):int((at + length) * RATE)])):
            continue
        if any(at < b + 3 and a < at + span + 3 for a, b in taken):
            continue
        here = old[int(at * RATE):int((at + max(span, 0.05)) * RATE)]
        # Muting a pause, or turning one down, changes nothing anybody could hear.
        if kind in ("mute", "louder", "quieter", "replace") and rms(here) < level * 0.4:
            continue
        taken.append((at, at + span))
        edits.append({"kind": kind, "old": at, "seconds": length})
    edits.sort(key=lambda e: e["old"])
    out, at = array.array("h"), 0
    for e in edits:
        start = int(e["old"] * RATE)
        size = int(e["seconds"] * RATE)
        out.extend(old[at:start])
        e["new"] = len(out) / RATE
        part = old[start:start + size]
        at = start + size
        if e["kind"] == "cut":
            part = array.array("h")
        elif e["kind"] in ("insert", "replace"):
            for _ in range(50):
                p = rng.randrange(len(spare) - size)
                part = spare[p:p + size]
                if rms(part) > level * 0.4:
                    break
            if e["kind"] == "insert":
                at = start
        elif e["kind"] == "music":
            part = array.array("h", (clip(v - a + b) for v, a, b in zip(part, beds[0][start:start + size], beds[1][start:start + size])))
        elif e["kind"] == "mute":
            part = array.array("h", bytes(2 * size))
        elif e["kind"] in ("louder", "quieter"):
            e["db"] = rng.uniform(4, 6 if e["kind"] == "louder" else 12) * (1 if e["kind"] == "louder" else -1)
            part = array.array("h", (clip(v * 10 ** (e["db"] / 20)) for v in part))
        else:
            e["under_voice_db"] = rng.uniform(-12, 3)
            e["noise"], added = noise(rng, size, level * 10 ** (e["under_voice_db"] / 20))
            e["local_db"] = 20 * math.log10(max(1, rms(array.array("h", map(clip, added)))) / max(1, rms(part)))
            part = array.array("h", (clip(v + n) for v, n in zip(part, added)))
        out.extend(part)
    out.extend(old[at:])
    return out, edits


def score(edits, changes):
    used = set()
    answers = {}
    for e in edits:
        size = e["seconds"]
        e["result"], e["lines"], e["got"], e["covered"] = "missed", 0, [], 0
        for i, c in enumerate(changes):
            slack = c["slack_ms"] / 1000
            old0, old1 = (v / 1000 for v in c["old_ms"])
            new0, new1 = (v / 1000 for v in c["new_ms"])
            old_size = 0 if e["kind"] == "insert" else size
            new_size = 0 if e["kind"] == "cut" else size
            if old0 > e["old"] + old_size + NEAR + slack or old1 < e["old"] - NEAR - slack or new0 > e["new"] + new_size + NEAR + slack or new1 < e["new"] - NEAR - slack:
                continue
            used.add(i)
            e["lines"] += 1
            e["got"].append((c["change"], new0, new1))
            if e["kind"] in ("cut", "insert"):
                got = old1 - old0 if e["kind"] == "cut" else new1 - new0
                right = abs(got - size) <= 0.1 and abs(old0 - e["old"]) <= NEAR + slack
            else:
                right = new0 < e["new"] + size and new1 > e["new"] and new0 >= e["new"] - 0.5 and new1 <= e["new"] + size + 0.5
            if right and c["change"] == KIND[e["kind"]]:
                e["result"] = "found"
                e["covered"] += 1 if e["kind"] in ("cut", "insert") else max(0, min(new1, e["new"] + size) - max(new0, e["new"])) / size
                answers.setdefault(i, []).append(e)
            elif e["result"] == "missed":
                e["result"] = "wrong kind"
    for e in edits:
        e["shares_line"] = any(len(mine) > 1 and e in mine[1:] for mine in answers.values())
    return [c for i, c in enumerate(changes) if i not in used]


def make(name, seed, minutes, folder):
    """Makes one pair of recordings, or finds the one an earlier run kept."""
    facts = folder / f"{name}-{seed}-{minutes or 0}.json"
    if facts.exists():
        return json.loads(facts.read_text())
    rng = random.Random(f"{name} {seed}")
    recipe = SETS[name]
    with tempfile.TemporaryDirectory() as temporary:
        tmp = Path(temporary)
        length = minutes * 60 if minutes else rng.uniform(150, 420)
        voices = rng.sample(recipe["voices"], 2)
        half = speech(rng, tmp, voices[0], length / 2) + speech(rng, tmp, voices[1], length / 2)
        spare = speech(rng, tmp, voices[0], 125)
        has_music = rng.random() < 0.5
        bed = music(rng, rng.choice(recipe["roots"]), length) if has_music else None
        # Under everything, or only at the start like an intro.
        if bed and rng.random() < 0.5:
            bed = bed[:int(length * RATE / 5)] + array.array("h", bytes(2 * (len(half) - int(length * RATE / 5))))
        beds = None
        if bed:
            gain = rng.uniform(0.1, 0.35)
            other = music(rng, rng.choice(recipe["roots"]) * 1.1, length)
            beds = [array.array("h", (int(v * gain) for v in b)) for b in (bed, other)]
        old = mix(tmp, [(half, 1.0)] + ([(beds[0], 1.0)] if beds else []))
        fps = rng.choice((24, 25, 30000 / 1001, 30)) if name == "between-steps" else None
        if name == "unedited":
            new, edits = old, []
        else:
            new, edits = edit(rng, old, spare, rng.randint(12, 30) if minutes else rng.randint(12, 20) if fps else rng.randint(3, 10), beds, fps)
        first, second = rng.choice(recipe["encoders"]), rng.choice(recipe["encoders"])
        sound = rng.choice(recipe["sound"])
        a, b = (f"{name}-{seed}-{minutes or 0}-{side}.{how[0]}" for side, how in (("old", first), ("new", second)))
        write(folder / a, old, "anull", first[1], first[2])
        write(folder / b, new, sound, second[1], second[2])
    made = {"seed": seed, "files": [a, b], "seconds": round(length), "fps": fps, "music": has_music, "old": first, "new": second, "sound": sound, "edits": edits}
    facts.write_text(json.dumps(made))
    return made


def one(name, seed, minutes, keep):
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(keep or temporary)
        r = make(name, seed, minutes, folder)
        began = time.monotonic()
        run = subprocess.run([str(HERE / "video-diff"), "--sound", "--json", *(str(folder / f) for f in r["files"])], capture_output=True, text=True)
        r["took"] = round(time.monotonic() - began, 1)
    if run.returncode not in (0, 1):
        sys.exit(f"seed {seed} failed: {run.returncode} {run.stderr}")
    report = json.loads(run.stdout)
    r["only_bigger_changes"] = report["only_bigger_changes"]
    r["false_flags"] = score(r["edits"], report["changes"])
    for c in r["false_flags"]:
        c["after_edit"] = sum(e["new"] * 1000 < c["new_ms"][0] for e in r["edits"])
    return r


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("set", choices=SETS)
    ask.add_argument("first", type=int)
    ask.add_argument("count", type=int)
    ask.add_argument("--minutes", type=int)
    ask.add_argument("--keep", help="keep the recordings in this folder, and use them again next time")
    ask.add_argument("--out", help="write every result to this file as JSON lines")
    args = ask.parse_args()
    results = []
    for seed in range(args.first, args.first + args.count):
        r = one(args.set, seed, args.minutes, args.keep)
        results.append(r)
        bad = [e for e in r["edits"] if e["result"] != "found"]
        print(f"seed {seed}: {len(r['edits']) - len(bad)}/{len(r['edits'])} found, {len(r['false_flags'])} false, {r['took']} s for {r['seconds']} s,"
              f" music={r['music']} {r['old'][1]}{r['old'][2]} -> {r['new'][1]}{r['new'][2]} {r['sound']}{' ROUGH' if r['only_bigger_changes'] else ''}")
        for e in bad:
            print("   ", e["result"], {k: round(v, 3) if isinstance(v, float) else v for k, v in e.items() if k != "result"})
        for c in r["false_flags"][:8]:
            print("    false flag after edit", c["after_edit"], c["change"], c["new_time"], c.get("level_db", ""))
        sys.stdout.flush()
        if args.out:
            with open(args.out, "a") as f:
                f.write(json.dumps(r) + "\n")
    edits = [e for r in results for e in r["edits"]]
    print(f"\n{args.set}: {len(results)} pairs, {sum(r['seconds'] for r in results) / 60:.0f} minutes")
    for kind in KIND:
        mine = [e["result"] for e in edits if e["kind"] == kind]
        if mine:
            print(f"  {kind:8} {len(mine):4} edits  {mine.count('found'):4} found  {mine.count('wrong kind'):4} wrong kind  {mine.count('missed'):4} missed")
    swaps = [e["lines"] for e in edits if e["kind"] == "music"]
    if swaps:
        print(f"  lines for each music swap: {sorted(swaps)}")
    flags = [c["after_edit"] for r in results for c in r["false_flags"]]
    print("  false flags before the first edit, after the first, and so on:", [flags.count(n) for n in range(max((len(r["edits"]) for r in results), default=0) + 1)])
    # Ways the rule above is generous, so they can be taken into account.
    found = [e for e in edits if e["result"] == "found"]
    print(f"  of those found: {sum(e['covered'] < 0.5 for e in found)} have less than half of the edit covered, {sum(e['lines'] > 1 for e in found)} have more than one line,"
          f" {sum(e['shares_line'] for e in found)} share a line with an earlier edit")
    for low, high in ((0, 0.15), (0.15, 0.5), (0.5, 999)):
        mine = [e["result"] for e in edits if low <= e["seconds"] < high]
        if mine:
            print(f"  {low} to {high} s: {mine.count('found')} of {len(mine)} found, {mine.count('wrong kind')} wrong kind")
    print(f"  all: {sum(e['result'] == 'found' for e in edits)} of {len(edits)} found, {sum(e['result'] == 'wrong kind' for e in edits)} wrong kind,"
          f" {sum(len(r['false_flags']) for r in results)} false flags in {sum(bool(r['false_flags']) for r in results)} pairs")


if __name__ == "__main__":
    main()
