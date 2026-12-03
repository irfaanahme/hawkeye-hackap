# HawkEye

HawkEye reconstructs a campus incident timeline from two CCTV archives whose clocks disagree. It detects crossings, estimates the difference between recorder clocks, and links each observation to its original frame and clip.

## Start here

This is the source for **HackAP Campus Vision AI, Problem 7**, incident timeline reconstruction from disjoint DVRs.

1. Clone this repository or download its source ZIP and extract it to a writable folder.
2. Start HawkEye for your platform.
   - **Windows:** Double-click `Start HawkEye.cmd`.
   - **macOS or Linux:** Run `bash "Start HawkEye.command"` in the project folder.
3. Keep the terminal open and follow the local URL printed there. The first launch installs the core dependencies and generates three synthetic demo cases. Later launches of those cases can run offline.

Use the [manual setup guide](portable/SETUP.md) if the launcher cannot install dependencies. The three generated cases run without downloading a model. For broader supported archive questions, install Ollama and run `ollama pull llama3.2:3b` once before using it offline. YOLO11n is optional for processing original footage.

The repository contains source, tests and methods. The PoC video and deck are in the submission folder shared with the organizers. Local recordings, model weights, and the team's analysis cache are excluded.

## Rehearse the demo

1. From the service entrance title scene, choose **Watch both angles** to play the matched crossing from both original simulated clips. Close the screening to return.
2. Choose **Reconstruct the crossing**. Follow camera B as its clock advances by 46.985 seconds and the west approach moves ahead of the east exit. Use **Replay the clock gap** to reverse the reveal. **Re-index footage** calculates a fresh result from the clips. If there is no saved result yet, choose **Analyze recordings** first.
3. Click a matched doorway event. Use **Compare angles** to open the wipe, then drag the divider or adjust it with the arrow keys. **Show crop** and **Open clip** open the corresponding evidence from the selected camera.
4. Ask **“What happened at the shared doorway?”** Click an evidence link in the answer.
5. Open **Annex · blind test** and run it. The cameras have different color casts and gaps at different times. The expected correction is withheld from the solver.
6. Open **Missing overlap** and run it. HawkEye leaves the clocks unresolved and keeps the original footage available for review.

For a judge-selected test, expand **Blind clock test** and add any shift between −300 and +300 seconds to the second recorder. Only the reported start times of its clips change. The solver estimates the new correction from the observed crossings.

## What each component does

- OpenCV decodes clips. Background subtraction and lightweight tracking extract crossings in the simulated cases. The optional YOLO11 and ByteTrack path supports person detection on fixed-camera footage.
- The solver finds candidate offsets from crossings at the same marked physical line and in the same direction. Acceptance requires at least four matches, a clear lead over competing shifts and agreement across two portions of the recording. The first camera provides the reference time.
- SQLite stores observations, evidence coordinates, and original and corrected times. Local Llama 3.2 3B converts supported questions into filters. Python builds the answer from validated query results.
- **Live input** uses the laptop webcam after you grant browser permission. Start with an empty scene, then walk across the center of the view. The stream writes crossings and evidence to a separate local session in the same event store format.

## Reproduce validation

With the core dependencies installed, generate the three synthetic cases and run the tests and benchmark.

```sh
.venv/bin/python -m hawkeye prepare
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m hawkeye benchmark
```

The benchmark reads the known offsets only after processing footage. In the simulated cases, it matches detected crossings to annotations made during scene generation, then compares cross-camera event order before and after correction. It excludes pairs within 0.75 seconds of each other. `data/benchmark.json` records the results. An observation is a camera sighting, so a single shared crossing can produce two observations.

The local **EPFL laboratory** case uses cameras 1 and 3 of [EPFL CVLab's six-person laboratory sequence](https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/). The test reduced the source recordings to 6 fps, introduced separate two-second gaps, and injected a clock difference. With the camera calibration corrected, HawkEye recovered −82.967 s against a known −83.000 s, with 68 matched crossing observations. See the [validation results](validation/RESULTS.md) for outdoor positives, unrelated videos and the single-line limitation. For a fresh research run, place `6p-c1.avi`, `6p-c3.avi`, and `calibration-6p.txt` in a folder, then run `.venv/bin/python -m hawkeye research /path/to/that/folder --weights data/yolo11n.pt`. The submission video uses original simulated footage.

## Add local footage

With the local app installed, run this from the project folder, substituting the paths to your two recordings and the start time each recorder reports. Start times use the same date. The clocks may disagree by up to 15 minutes. Choose fixed views that share visible ground features.

```sh
.venv/bin/python -m hawkeye import-pair "/path/to/A.mov" "/path/to/B.mp4" --start-a 18:00:00 --start-b 17:59:13 --gates 2 --title "Team test"
```

On the first frame of A, click two ends of a real line on the ground, then a point on the side you want to call “entered.” Press Enter. Repeat for the second line. In B, mark the same physical lines in the same order and use the same real-world entry side. Use R to reset a line or Esc to cancel. Choose `--gates 1` if only one line is visible. Refresh the case list by reloading the app, choose **Team test**, and select **Analyze recordings**. On macOS and Linux, keep the original files in place for the importer's links. On Windows it uses a hard link or a copy when the original is on a different volume.

For fragmented archives or already calibrated cameras, copy one of the example case manifests in `data/cases/`. Keep the manifest and video clips in one folder. Enter each clip's recorder-reported start time in seconds, and mark the same physical line in both views. Line endpoints and a point on the entry side use coordinates normalized by the frame width and height. Set `detector` to `yolo` to detect people in real fixed-camera footage.

```sh
uv pip install --python .venv/bin/python -r requirements-vision.txt
.venv/bin/python -m hawkeye register /absolute/path/to/case.json
```

The prototype covers two fixed views with enough identifiable shared crossings to estimate a fixed offset. A reference camera provides relative chronology. Establishing actual wall-clock time requires a trusted clock. The live motion tracker works best with a static background.

[HackAP Campus Vision AI challenge brief](https://alcovepartners.com/assets/hackap-nov26/hackap-campus-vision-ai-problem-statements.pdf)

## Four-corner calibration

If both cameras see the same flat patch of ground, select four fixed landmarks that surround the activity, such as corners of paving stones. Click the same four physical points in perimeter order in each camera, starting at the same landmark. HawkEye projects eight corresponding crossing lines inside that patch. A tilted camera view is supported. Keep the points on one plane and the cameras stationary. With line calibration, pick the same physical first endpoint in both images so position measurements correspond.

```sh
.venv/bin/python -m hawkeye import-pair A.mov B.mp4 --start-a 18:00:00 --start-b 17:59:13 --floor --title "Courtyard"
```

## Local evidence tools

In the team’s research workspace, **Archive search · overlap** compares 25 seconds from camera B against 198 seconds from camera A. **Archive search · different-take** uses the same background with unrelated activity. The original 47-second service-entrance demo is available in the case list.

| Local API | What the reviewer gets |
|---|---|
| `GET /api/cases/{id}/moment?seconds=72065` | Source filenames and seek positions at a chosen reference-camera time. Each camera reports available, no recording, or unresolved. |
| `GET /api/cases/{id}/replay` | A five-second synchronized MP4 around the first matched crossing. Optional `seconds` chooses the reference time and `duration` takes 0.5–15 seconds. The excerpt stops at the first source clip boundary. Labels show the computed recorder times on the 12 fps replay. |
| `GET /api/cases/{id}/report` | Downloadable ZIP with offline HTML, paired evidence frames, crops, CSV timeline, clip checksums, recorded gaps and JSON. Extract and open `index.html`. |
| `GET /api/cases/{id}/runs/{run}/report` | The evidence report for one particular completed run, including after re-analysis. |

The current workspace question “When was the doorway busiest?” finds the earliest 10-second window with the most indexed crossings, counting matched camera sightings once. The saved frames support the answer. “Show all crossings” and “What happened at the shared doorway?” also have a local fallback if Ollama is unavailable.

To check whether the source clips, saved evidence and SQL index agree with a completed run, run `.venv/bin/python -m hawkeye verify service-entrance`. A mismatch produces a nonzero exit code. These checks detect accidental changes against the locally saved record. They do not establish legal chain of custody.

Ordinary analysis reads the videos again. The workspace’s nonzero blind clock shift can reuse detections after checking file content, model, dependency versions, calibration and evidence checksums. The clock solver always runs again. CLI users can explicitly request this mode with `analyze CASE --reuse-detections`. Each clip records the run its detections came from.

## Lab door and hallway case

Generate and register this optional simulation with `.venv/bin/python validation/lab_incident.py`. Then select **Lab door · incident reconstruction** and ask **“Reconstruct the chronological timeline outside the lab between 8:00 PM and 10:00 PM. Who was in the hallway within 5 minutes of the door opening?”** The machine-generated example uses a separately calibrated door appearance, time-stamped H.264 fragments and a hallway region. Returned tracks are anonymous and local to each clip. The count includes detections in the recorded portion of the search window. The door transition time uses the first frame of the stable open appearance; the evidence frame shows the confirming state. The export includes `Reconciled_Time`, `Entity_ID`, `Event_Type` and `Camera_ID`.

For an imported phone case, use a calibration clip of the same door with the phone fixed in the same position. Pick one unoccluded closed and one open frame. Measure each rectangle as left, top, right and bottom fractions of that camera's image. The example coordinates and times below must be replaced with measurements from your footage.

```sh
.venv/bin/python -m hawkeye calibrate-door CASE_ID --camera A --reference-clip calibration.mov --closed-at 1 --open-at 4 --door-rect 0.23 0.14 0.42 0.66 --hallway-camera B --hallway-rect 0.15 0.40 0.90 0.95
```

The command prints a new case ID. Analyze that version. Use the actual camera IDs from the manifest. On YOLO runs, the SQLite table `visual_embeddings` stores normalized appearance vectors for the detected-person crops. These features do not establish identity. A time-stamped DVR export may set `clock_source` to `filename_and_metadata` per clip, with case-level `recorder_date` (YYYY-MM-DD). That mode checks a filename timestamp such as `A_20261201T200500.mp4` against the embedded `creation_time` encoded on the same UTC basis. Use manual recorder starts for ordinary phone files.

To query indexed live crossings, POST JSON containing `question` to `/api/live/{session_id}/ask`. Each returned observation includes the camera, recorded time, bounding box and a retrievable crop URL. For an independent field score, record a visible early and late marker in both original videos, keep those marks out of the solver, and run the scorer on the completed run. Substitute case ID, run ID and clip-relative marker times. Score the unrelated take with `--different-take` in place of both marker pairs.

```sh
.venv/bin/python validation/field_score.py data/runs/CASE_ID/RUN_ID/result.json --marker A_EARLY B_EARLY --marker A_LATE B_LATE
```

The [full brief review and field checklist](validation/BRIEF_REVIEW.md) covers all seven tracks, the sample query and which capabilities still need original phone footage.
