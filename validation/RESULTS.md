# HawkEye validation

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

## Calibrated floor trajectories · 3 December 2026

The revised solver checks whether two spatially distinguishable tracked paths support the same clock correction when the original timing checks are inconclusive. Each path must match across three or more floor lines. Across both, at least eight crossing pairs must span six seconds. The separate path estimates must agree within 0.30 seconds, and each must predict every selected crossing on the other within the 0.55-second tolerance. A strong competing correction stops recovery. A separate check rejects a timing match if at least two track pairs repeatedly land far apart on corresponding calibrated lines and at least two-thirds of the position comparisons differ by 0.30 or more of the line length.

| Paired evaluation | Previous solver | Revised solver |
| --- | --- | --- |
| Six scored overlapping terrace windows | 4 correct, 2 unresolved | 5 correct, 1 unresolved |
| All 66 disjoint same-take or different-take combinations across these windows | 66 unresolved | 66 unresolved |
| Six trials with the genuine target sequence duplicated 300 seconds later | 6 ambiguous, all declined | 6 ambiguous, all declined |
| Three camera pairings on terrace take 2, four 30-second windows | 7/12 genuine correct, 36/36 disjoint declined | 7/12 genuine correct, 36/36 disjoint declined |
| Three camera pairings in the separate four-person lab, four 30-second windows | 7/12 genuine correct, 36/36 disjoint declined | 7/12 genuine correct, 36/36 disjoint declined |
| 5,000 overlapping simulated pairs, seed 170431 | 4,690 correct, 310 unresolved | 4,692 correct, 308 unresolved |
| 5,000 unrelated simulated pairs, same seed | 11 false alignments, 4,989 unresolved | 11 false alignments, 4,989 unresolved |
| 8,000 overlapping simulated pairs, fresh seed 284791 | 7,436 correct, 564 unresolved | 7,441 correct, 559 unresolved |
| 8,000 unrelated simulated pairs, fresh seed 284791 | 25 false alignments, 7,975 unresolved | 19 false alignments, 7,981 unresolved |

The recovered terrace pair covers seconds 160–198. Raw uploads with four floor landmarks, YOLO11n and ByteTrack gave **+201.607 s** against **+201.500 s** injected. The two paths estimated +201.792 s and +201.599 s across 13 crossing pairs. The downloadable report contained the two estimates and the frame pairs. The remaining sparse 20-second pair contained four floor crossings from one local track in each view, of which three were compatible. Both solvers declined it.

On the recovered pair, independently perturbing each corner in each camera by up to 1, 3 or 6 source pixels per coordinate gave +201.667 s, +201.617 s and +201.697 s. The different-take controls stayed unresolved at all three settings. Each magnitude used one seeded landmark placement. The simulated stress test included noisy times and positions, missing detections and repeated routes. It benchmarks the solver given tracks. The video-based results use detector outputs and reuse source cameras and footage.

The separate campus geometry remained difficult. Both solvers declined the genuine and different-take pairs for seconds 0–30, 30–42 and 0–42. Those intervals overlap across tests. The six original terrace positives were inspected during development. On terrace take 2 we ran three cameras through the detector for four prespecified 30-second windows. An experimental veto on one spatially inconsistent track reduced correct alignments from 7/12 to 5/12. We discarded that veto. The final two-track veto preserved 7/12 genuine alignments and declined all 36 disjoint comparisons, matching the previous release on this take.

Increasing YOLO inference size from 416 to 640 pixels and lowering detection confidence from 0.22 to 0.18 did not recover the sparse 20-second terrace or 30-second campus pairs. Their different-take controls also stayed unresolved. Production keeps the original detector settings. We independently compared the simulated v3 baseline with the prior Git revision on 2,078 real and synthetic event pairs. Verdicts, offsets, anchors and competing corrections matched.

On the subsequent four-person indoor recording, the algorithm was fixed before decoding. Cameras 0 and 1 aligned in all four windows. Cameras 0 and 2 aligned in none, and cameras 1 and 2 aligned in three. All 36 disjoint comparisons were declined. Viewpoint and track quality matter even within a single room.

We also tested whether the operator could recover the unresolved short terrace pair by providing more of the same recordings. Against an injected −92.400 s, the first 20 seconds stayed unresolved. Extending coverage to 40, 60 and 90 seconds returned −92.268 s, −92.475 s and −92.476 s. Every different-take control stayed unresolved. This prefix experiment scored the events from a single 90-second decode per source. These durations describe one scene.

Reproduce the floor replay, simulation and new video test with these commands. The video tests expect files for cameras 0, 1 and 2 with the published calibration in each scene directory. Video data stays local. See F. Fleuret, J. Berclaz, R. Lengagne and P. Fua, *Multi-Camera People Tracking with a Probabilistic Occupancy Map*, IEEE TPAMI, 2008. [EPFL CVLab recordings](https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/)

```sh
.venv/bin/python validation/trajectory_trials.py --floor-work data/research/floor-validation
.venv/bin/python validation/trajectory_trials.py --count 2500 --seed 170431
.venv/bin/python validation/trajectory_trials.py --count 4000 --seed 284791
.venv/bin/python validation/trajectory_holdout.py /path/to/terrace /path/to/output --weights data/yolo11n.pt
.venv/bin/python validation/trajectory_holdout.py /path/to/lab /path/to/lab-output --scene 4p --weights data/yolo11n.pt
```
