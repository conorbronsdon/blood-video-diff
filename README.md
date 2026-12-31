# Blood Video Diff

Lists what changed between two versions of a video, so you only rewatch those moments. Written in [Blood](https://github.com/anomalyco/blood).

```sh
./video-diff old.mp4 new.mp4
```

```text
removed  old 0:12:30.000 to 0:12:40.083 (121 frames), cut is at 0:12:30.000 in new
changed  new 0:20:50.000 to 0:20:55.083 (61 frames), bottom left, old 0:21:00.083 to 0:21:05.166
removed  old 0:27:46.666 to 0:27:47.166 (6 frames), cut is at 0:27:36.583 in new
3 changes
```

It finds footage that was cut or added, then compares the rest frame by frame. Everything after a cut still lines up, so one early cut doesn't mark the whole video as changed. Both files can have different sizes and compression.

## Set up

You need [Blood 0.0.28](https://github.com/anomalyco/blood/releases/tag/v0.0.28), Clang 18 or newer, and FFmpeg.

```sh
blood build -o video-diff
```

It runs on your computer and sends nothing anywhere.

## Use it in a script

`--json` prints one JSON object with frame numbers, times and the changed area as percentages of the picture. Frames count from 0, and each range includes its first frame but not its last. The exit status is 0 for no changes found, 1 for changes and 2 for an error. If FFmpeg says a file is damaged, you still get the list, with a warning and exit status 2.

## What it can miss

- **Sound.** It compares pictures only.
- **Small or faint changes.** It looks at a 320x180 copy of each frame, so a fixed typo in small text can go unnoticed. Use it to decide what to rewatch, not as proof that nothing changed.
- **Exact cut points in still shots.** When neighboring frames look alike, the report says how far off a cut could be, such as "give or take 16 frames". A cut of a few frames can be missed there.
- **Different frame rates.** Both videos are compared at the slower rate, which can flag a few extra changes.
- **Moved footage.** It shows up as one removal and one addition.

## How well it works

This is an early version. We tested it on made-up edits, not yet on two real cuts of a finished video, which also have camera switches, captions and graphics. If it gets yours wrong, please [open an issue](https://github.com/conorbronsdon/blood-video-diff/issues).

We cut random pieces of 3 to 20 frames from 4.5 minutes of real footage of two people's faces at 12 frames per second, then compressed the result harder.

| Cuts | Flagged within half a second | Flags at nothing |
| ---: | ---: | ---: |
| 15 | 15 | 0 |
| 30 | 30 | 0 |
| 30 | 29 | 2 |
| 60 | 54 | 3 |

Compressing 2 minutes of the same footage again, once at the same size and once smaller, gave no false flags. A 55-minute 640x360 video at 12 frames per second took 43 seconds on 4 cores and 121 MB of memory, not counting FFmpeg's own. Larger videos take longer, because most of the work is reading them.

The footage is from [intel-iot-devkit/sample-videos](https://github.com/intel-iot-devkit/sample-videos).

## Check a change

`./verify.sh` runs every test. The ones in `test_media.py` make small videos with FFmpeg, edit them and check the report.

MIT license.
