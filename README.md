# Blood Video Diff

Lists what changed between two versions of a video or a sound recording, so you only go back to those moments. Written in [Blood](https://github.com/anomalyco/blood).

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

## Compare the sound

```sh
./video-diff --sound old.wav new.mp3
```

```text
removed  old 0:03:12.480 to 0:03:13.180 (0.70 seconds, give or take 0.18 seconds), cut is at 0:03:12.480 in new
muted    new 0:07:40.110 to 0:07:40.410 (0.30 seconds), old 0:07:40.810 to 0:07:41.110
quieter  new 0:15:02.050 to 0:15:09.900 (7.85 seconds), by about 8 dB, old 0:15:02.750 to 0:15:10.600
changed  new 0:31:20.000 to 0:31:20.120 (0.12 seconds), old 0:31:20.700 to 0:31:20.820
4 changes
```

It takes audio files as well as videos, in any format FFmpeg can read. The two files can have different formats, bit rates and overall loudness. It looks for cut and added parts across the whole file, then lines up everything after them to the sample, so one edit doesn't throw off the rest of the list. We tested cuts of up to 74 seconds and inserts of up to 2 minutes.

Four or more changes in a row, each within three seconds of the last, are listed as one that comes "on and off". That's how new music under the same voice usually looks.

[audio_diff](https://github.com/cozec/audio_diff), a Python project, did this kind of sound comparison earlier. It can also draw plots and write Audacity labels.

## Set up

You need [Blood 0.0.28](https://github.com/anomalyco/blood/releases/tag/v0.0.28), Clang 18 or newer, and FFmpeg.

```sh
blood build -o video-diff
```

It runs on your computer and sends nothing anywhere.

## Use it in a script

`--json` prints one JSON object with frame numbers, times and the changed area as percentages of the picture. Frames count from 0, and each range includes its first frame but not its last. The exit status is 0 for no changes found, 1 for changes and 2 for an error. If FFmpeg says a file is damaged, you still get the list, with a warning and exit status 2.

With `--sound`, times are in milliseconds (`old_ms`, `new_ms`) in place of frame numbers, `level_db` says how much louder or quieter a part got, and `times` is how many changes one line covers.

## What it can miss

- **Whatever you didn't ask for.** Each run compares either the pictures or, with `--sound`, the sound.
- **Small or faint changes.** It looks at a 320x180 copy of each frame, so a fixed typo in small text can go unnoticed. Use it to decide what to rewatch, not as proof that nothing changed.
- **Exact cut points in still shots.** When neighboring frames look alike, the report says how far off a cut could be, such as "give or take 16 frames". A cut of a few frames can be missed there.
- **Different frame rates.** Both videos are compared at the slower rate, which can flag a few extra changes.
- **Moved footage.** It shows up as one removal and one addition.
- **Large graphics that changed timing.** If one slips out of time twice in the same shot, it can be reported as a cut and an addition, though the footage never moved.

With `--sound`:

- **Quiet sounds under louder ones.** Low thumps under someone talking are the weak spot. So are changes more than 40 dB below the loudest parts, such as different room noise in a pause.
- **Very short changes.** Dropouts under 0.05 seconds and clicks under 0.01 seconds often go unlisted. At the very start or end of a file, added or missing sound under 0.06 seconds is never listed, because saving as MP3 or AAC adds about that much.
- **Small level changes.** Under about 3 dB is never listed, and the smallest we tested was 4 dB.
- **Anything done to the whole file.** An overall change in loudness, tone or compression isn't listed.
- **Left and right.** Both channels are mixed into one first, so a change in only one of them is fainter, and a swap isn't seen.
- **High pitches.** Nothing above about 6 kHz is compared, because small files often drop it.
- **Automatic loudness tools.** Ones that keep turning the level up and down can add false "louder" and "quieter" lines, or raise the limit so small changes are missed. When the files differ all the way through, it says so, and an empty list reads "no big changes found", still with exit status 0.
- **Changed speed or pitch.** A version that was sped up, slowed down or retuned won't line up.
- **Exact cut points in pauses.** One stretch of quiet is like another, so the report says how far off a cut could be.

Use it to decide what to listen to again. An empty list isn't proof that nothing changed.

## How well it works

This is an early version. If it gets yours wrong, please [open an issue](https://github.com/conorbronsdon/blood-video-diff/issues).

### Pictures, on real cuts

We compared four versions of one finished 56-minute interview, in three pairs. It has camera switches, captions and animated graphics. Then we checked the results against the full-size video, separately from the tool.

- **Changes it listed:** all 349 were real differences, though some were too faint to matter.
- **Footage cut or added:** it found all three edits we know of: 1 frame cut, 5 frames cut and 2 frames added.
- **Moments it called unchanged:** we checked 600 at random. In 13 the pictures visibly differed, always inside a graphic. Most were drifting sparks, but a few were captions that had moved or changed a moment earlier or later.

The first run also reported two cuts that never happened, where a graphic had changed timing. That is fixed, and the numbers above are from after the fix.

Each pair took 6 to 7 minutes at 1280x720 and 24 frames per second, on 5 cores.

### Pictures, on made-up cuts

We ran this before the fix above. We cut random pieces of 3 to 20 frames from 4.5 minutes of real footage of two people's faces at 12 frames per second, then compressed the result harder.

| Cuts | Flagged within half a second | Flags at nothing |
| ---: | ---: | ---: |
| 15 | 15 | 0 |
| 30 | 30 | 0 |
| 30 | 29 | 2 |
| 60 | 54 | 3 |

Compressing 2 minutes of the same footage again, once at the same size and once smaller, gave no false flags. A 55-minute 640x360 video at 12 frames per second took 43 seconds on 4 cores and 121 MB of memory, not counting FFmpeg's own. Larger videos take longer, because most of the work is reading them.

The footage is from [intel-iot-devkit/sample-videos](https://github.com/intel-iot-devkit/sample-videos).

### Sound, on made-up edits

This hasn't been tried on real recordings yet. We made speech with FFmpeg's built-in voices, some of it with music underneath, edited it at random, then saved both versions as MP3, AAC, Opus, Vorbis or FLAC. Some new versions also got a level change, tone change or compressor.

The limits were set on 25 other pairs. These results are from 37 pairs made afterwards with different voices, words, music and edits, nearly 4 hours in all:

| Edit | Made | Listed correctly | Listed under another name | Missed |
| --- | ---: | ---: | ---: | ---: |
| Cut, 0.08 to 40 seconds | 48 | 48 | 0 | 0 |
| Insert, 0.08 to 120 seconds | 45 | 45 | 0 | 0 |
| Mute | 56 | 56 | 0 | 0 |
| Other words, same length | 46 | 46 | 0 | 0 |
| Other music under the voice | 12 | 12 | 0 | 0 |
| Louder, by 4 to 6 dB | 42 | 36 | 3 | 3 |
| Quieter, by 4 to 12 dB | 42 | 37 | 4 | 1 |
| Added knock, beep or hiss | 50 | 40 | 1 | 9 |

- **Lines at nothing:** none in those pairs. In 24 more pairs with no edits there were 4, all where an automatic loudness tool had turned the level down at the start or end.
- **Missed sounds:** eight of the nine were low knocks, and one was a hiss. All were at least 9 dB quieter than the voice at that moment. While setting the limits we also saw it miss a knock only 5 dB quieter.
- **Several lines for one edit:** five edits were listed as two to five lines each.
- **Missed level changes:** all four were in files that also went through a compressor, which evens out level changes.
- **Edits that aren't a round length:** 12 of the 37 pairs had 12 to 18 edits each, starting and ending on video frames at 24, 25, 29.97 or 30 frames per second. No false lines built up after them.

On the 25 edited pairs used to set the limits, 187 of 191 edits were listed correctly, with no lines at nothing. On the 24 unedited pairs used for that there were 11, again all from automatic loudness tools.

An hour-long pair took just under a minute on 2 cores of a busy computer and 269 MB of memory, not counting FFmpeg's own. Longer recordings need more, because both are held in memory. `eval_sound.py` makes the same recordings again and repeats the test. It needs an FFmpeg with the flite voices.

## Check a change

`./verify.sh` runs every test. The ones in `test_media.py` and `test_sound.py` make small videos and recordings with FFmpeg, edit them and check the report.

MIT license.
