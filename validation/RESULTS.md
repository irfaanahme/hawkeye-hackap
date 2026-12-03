# HawkEye validation · 1 December 2026

HawkEye recovered a fixed clock correction on two new outdoor pairs and declined four pairs from different times or takes. With a single shared line, most positive outdoor trials stayed unresolved. These results describe a calibrated two-camera prototype.

## Real video, decoded end to end

EPFL CVLab filmed multiple synchronized views of the same pedestrian activity. We used the published camera calibration to put shared lines in the two views, reduced the frame rate and injected an offset into the recorder-start metadata. The detector and solver received video, lines and recorder metadata. The known correction was used for scoring. A positive correction means adding seconds to camera B to express its events on camera A's clock. The original source videos are for local research. [EPFL CVLab recordings and terms](https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/)

| Source pair | Known B correction | Recovered | Absolute error | Crossing matches |
|---|---:|---:|---:|---:|
| Indoor lab, cameras 1 and 3, 6 fps | −83.000 s | −82.967 s | 0.033 s | 68 |
| Terrace take 1, cameras 0 and 1, seconds 20–60, 6 fps | +137.250 s | +137.320 s | 0.070 s | 60 |
| Terrace take 1, same cameras, seconds 85–125, 5 fps, a different two-second gap in each view | −61.500 s | −61.583 s | 0.083 s | 71 |
| Same terrace take, early A with late B and late A with early B | No overlap | Both unresolved | — | 0 |
| Terrace take 1 A with take 2 B, once early and once late | Different takes | Both unresolved | — | 0 |

The outdoor tests used 11 common ground lines, fixed windows and the same acceptance rule for every pair. We ran both recordings through YOLO11n, ByteTrack, line crossing extraction, reconciliation, evidence export and SQLite on each pair. We did not train on these recordings or tune the rule on the outdoor outcomes. Both positive pairs share a location and camera geometry. Agreement with the injected offset measures relative clock accuracy, not the accuracy of person identification. Offsets are reported to milliseconds for reproducibility. The video frames are 167–200 ms apart; the crossing times use interpolation.

The previous indoor result used the camera calibration matrix in the wrong direction. The file maps image pixels to ground coordinates; projecting a marked ground line into the image requires its inverse. The indoor result above supersedes the earlier 228 ms / 52-match figure. The lab was used during development.

## What happens with one line

We retained one line's detections at a time and replayed every one of the 11 lines on every outdoor pair. Of 22 overlapping trials, 6 recovered the correct shift and 16 stayed unresolved. All 44 trials on disjoint footage stayed unresolved. These trials reuse the same videos and tracks. They illustrate sensitivity to line placement and activity and are not 66 independent camera pairs.

A separate test passed the two early outdoor files through the new local importer using two known ground lines (X160 and Y190). Both files decoded, yielding 48 observations. The importer used whole-second recorder inputs with a known relative correction of +137.000 s and recovered +136.651 s (0.349 s error). This exercised case creation and actual video processing with supplied line coordinates. A person clicking the calibration window was not part of the automated test.

## Browser import rehearsal · 3 December 2026

The **Add footage** workflow loaded two 25-second EPFL Terrace clips. The browser test marked four corresponding points from the published ground calibration and entered recorder starts with a known +37.750 s correction. YOLO11n and ByteTrack yielded 129 observations. HawkEye recovered +37.898 s (148 ms absolute error), matched 37 crossings, and returned a downloadable paired replay. Against a recording from a different take, HawkEye kept 106 source observations and returned **Unresolved**. The importer rejected corrupt videos, duplicate footage and collinear ground points.

## Failure reproduction and synthetic checks

The old solver accepted a correction of −113.850 s between nonoverlapping indoor clips, choosing nine matching crossings over eight for an alternative offset. The new solver rejects the saved observations from that exact failure. It checks the lead over competing offsets, the proportion of crossings explained in the overlapping time span and whether separately fitted portions of the footage support the same shift.

| Event-only stress trials | Correct related | Related unresolved | Incorrect related | False alignment on unrelated | Unrelated unresolved |
|---|---:|---:|---:|---:|---:|
| Development seed 41, 150 of each | 132 | 18 | 0 | 1 | 149 |
| Separate seed 20261203, 500 of each | 415 | 85 | 0 | 0 | 500 |

The generator creates irregular intervals and two directions on one line, drops observations independently with probability 0.15 per camera and adds ±0.16 s of timing noise. Unrelated pairs use independently generated crossings. The second seed was run with the rule fixed. These are tests of the clock solver only. Similar or periodic movement can coincide by chance. A confident alignment still warrants inspection of the source frames.

The simulated service-entrance case kept its +46.985 s estimate against +47 s, improving cross-camera ordering from 46/95 to 95/95 eligible pairs. The annex recovered −76.038 s against −76 s, improving ordering from 63/127 to 127/127. Pairs within 0.75 s are excluded. The missing-overlap simulation stayed unresolved.

## Repeat the tests

Run from the project root with the local dependencies installed.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m hawkeye benchmark
.venv/bin/python validation/stress.py --seed 41 --count 150
.venv/bin/python validation/stress.py --seed 20261203 --count 500
.venv/bin/python validation/terrace.py data/research/terrace-validation/originals data/research/terrace-validation/independent --weights data/yolo11n.pt
.venv/bin/python validation/single_gate.py data/research/terrace-validation/independent
```

The terrace script expects the three EPFL originals named `terrace1-c0.avi`, `terrace1-c1.avi`, `terrace2-c1.avi` and `calibration-terrace.txt`. It saves per-pair scores in `scores.json` and individual video runs under `runs/`. The single-line replay saves `single-gate.json`. Local research footage stays under the Git-ignored data directory.

## Boundaries for the demo

Both cameras must see enough of the same crossings in the same period. Someone marks the same physical lines and entry side in both views. Each recording needs its recorder-reported start time. The current solver searches a constant shift within ±15 minutes. The tests do not establish reliability on moving cameras, extremely dark scenes, gradual clock drift, arbitrary locations, or identifying individuals. The LLM has no role in measuring the clock shift. It translates supported questions into filters on the local evidence index. The original crossing cases have no physical door-state observations. The calibrated lab case now indexes a visible closed-to-open transition and hallway sightings. See [the organizer brief review](BRIEF_REVIEW.md) for the measured door, variable-frame-rate and two-hour tests.

## Local release candidate · extended tests

The spatial solver interpolates where a person crossed between two corresponding line endpoints. A timing hypothesis can be rejected when the order of crossing positions is inconsistent between cameras. When timing alone is ambiguous, a second pass requires both timing and location agreement. Existing manifests opt into positional comparisons by setting `ordered_endpoints` on corresponding gates. The four-corner importer derives eight lines on a shared ground patch and compensates for perspective along each line.

| Real-video test | Timing-only reference | Release candidate |
|---|---|---|
| Previously examined terrace windows, one line at a time | 6 correct of 22 genuine, 16 unresolved | 9 correct, 13 unresolved. All 44 unrelated trials unresolved |
| Four previously unused terrace windows, one line at a time | 6 correct of 44 genuine, 1 outside tolerance, 37 unresolved | 7 correct, 1 outside tolerance, 36 unresolved |
| Four-corner floor setup on the four additional terrace windows | 2 correct of 4 genuine | 2 correct of 4, 2 unresolved. All 16 disjoint pairs unresolved |
| 25-second clip against a 198-second terrace archive | Genuine pair unresolved | +37.916 s vs +37.750 s injected, 37 matches. Different-take comparison unresolved |
| New campus camera geometry, first 30 s from two views | Separate location check | Genuine pair unresolved with 35 observations. Different-take pair unresolved with 29 |


The floor-calibration tests project four landmarks with the published calibration. They exercise the generated lines and real detector, and omit error from a human placing the landmarks by hand. The paired comparison uses the same detections for both solvers. Missing crossings do not count as a correct alignment. The tolerance is 0.55 s. The single out-of-tolerance estimate missed by 0.627 s in both solvers. The 176 negative single-line trials across the additional terrace windows stayed unresolved. Windows and lines share cameras, pedestrians and views, so these are paired comparisons, not independent deployments. The additional terrace windows were evaluated during development before the final positional conflict check; the campus sequences and final stress seed provide separate checks. The campus and terrace sources are available for research through [EPFL CVLab](https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/).

For unequal recording lengths the solver checks timing in two parts of the shorter recording when the reference archive spans at least twice as long. This avoids demanding shared crossings in parts of a long archive that a short camera clip could never have seen. Reported corrections always put camera B on camera A’s clock.

On an additional fixed-seed synthetic test (93571), both solvers received the same 5,000 matching and 5,000 unrelated event pairs. Each crossing had a noisy line position. Timing alone aligned 4,224 genuine pairs correctly and falsely aligned 8 unrelated pairs. The release aligned 4,241 correctly and falsely aligned 3 unrelated pairs. Both declined the other genuine pairs (776 and 759, respectively). On development seed 26307 with 2,000 pairs per class, the same comparison was 1,667 to 1,676 genuine successes and 5 to 4 unrelated false alignments. This tests the clock solver; it does not measure camera detection accuracy.

```sh
.venv/bin/python validation/position_stress.py --count 5000 --seed 93571
.venv/bin/python validation/floor_trials.py data/research/terrace-validation --work data/research/floor-validation --weights data/yolo11n.pt
.venv/bin/python validation/partial.py data/research/terrace-validation/originals data/research/archive-search --weights data/yolo11n.pt
.venv/bin/python validation/campus.py data/research/campus-validation data/research/campus-validation/rerun --weights data/yolo11n.pt
```
