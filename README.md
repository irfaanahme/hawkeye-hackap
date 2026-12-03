![A CCTV camera beside a separate analog clock](docs/media/hawkeye-banner.webp)

# HawkEye

**Reconstruct an incident timeline from two CCTV recorders that disagree.**

Offline proof of concept for HackAP Campus Vision AI, Problem 7.

[Run it locally](#quick-start) · [See the reconstruction](#see-the-reconstruction) · [How it works](#how-it-works) · [Validation](#validation)

## See the reconstruction

In the service-entrance simulation, both cameras capture the same doorway crossing. One recorder says **18:00:05.995**. The other says **17:59:19.010**. HawkEye recovers a **+46.985 s** correction using shared crossings. The approach moves ahead of the exit, and each event still links to its source frame.

<details>
<summary><strong>Compare the recorder timeline and the corrected timeline</strong></summary>

<img src="docs/media/clock-reveal.webp" width="800" alt="The raw recorder timestamps put the exit first. The corrected HawkEye timeline puts the approach first." />

<em>Screen capture from the service-entrance simulation.</em>

</details>

## Quick start

Clone this repository or download its source ZIP to a writable folder.

```sh
git clone https://github.com/irfaanahme/hawkeye-hackap.git
cd hawkeye-hackap
```

| Platform | Start HawkEye |
| --- | --- |
| macOS or Linux | Run `bash "Start HawkEye.command"` |
| Windows | Double-click `Start HawkEye.cmd` |

Open the local URL printed in the terminal and keep the terminal open. The first launch installs the core dependencies and generates three synthetic demo cases. Those cases work offline on later launches. See [manual setup](portable/SETUP.md) if you prefer to install the dependencies yourself.

1. Select **Watch the clocks lock** to see the correction. Open the workspace to rerun it with **Re-index footage**.
2. Select a matched crossing and open **Compare angles** to inspect both source views.
3. Try **Annex · blind test** for fragmented footage and **Missing overlap** for a case HawkEye leaves unresolved.
4. Open **Workspace → Add footage** to try two of your own clips.

## How it works

| Stage | What HawkEye does | Source |
| --- | --- | --- |
| **Read footage** | OpenCV reads the frames and timestamps. The bundled simulations use motion tracking. The real-footage path supports YOLO11n and ByteTrack. | [Vision](hawkeye/vision.py) |
| **Align clocks** | Shared ground-line crossings suggest candidate offsets. The solver checks the lead over competing offsets and agreement across the recording. Camera A sets the reference clock. | [Reconstruction](hawkeye/engine.py) |
| **Inspect evidence** | The SQLite index keeps the original and reconciled times, camera IDs, observed tracks, and source-frame coordinates. | [Evidence export](hawkeye/archive.py) |
| **Ask the archive** | Optional local Llama 3.2 3B translates supported questions into filters. The app answers from indexed records and cites the frames. | [Query engine](hawkeye/query.py) |

For uploaded footage in person-detection mode, YOLO11n detects people in individual frames. ByteTrack links detections across frames within each camera clip. The clock solver compares calibrated crossing times, directions and positions between cameras and can abstain when competing offsets fit. The optional local Llama 3.2 3B maps supported natural-language questions to filters over the evidence index. The reported offset comes from the measured crossings.

The core demo works with the included simulator and local query fallbacks. For broader supported questions, install Ollama and run `ollama pull llama3.2:3b` once before taking the app offline. The [setup guide](portable/SETUP.md#person-detection-for-original-footage) covers the optional YOLO dependencies.

## Validation

| Test | Measured outcome |
| --- | --- |
| Service entrance, simulated | **46/95 → 95/95** eligible cross-camera pairs in order. **15 ms** error against the injected +47 s shift. |
| Fragmented annex, simulated | **63/127 → 127/127** eligible pairs in order. **38 ms** clock error. |
| EPFL recorded footage | **33–83 ms** clock error on three calibrated camera pairs with injected shifts. |
| Calibrated terrace footage, six previously scored overlapping windows | **5/6** correct with the two-path check, up from **4/6**. All **66** disjoint pairings stayed unresolved. |

The prototype handles two fixed views and a constant clock offset. Reconstruction depends on having enough shared activity. Camera A provides relative chronology, and civil time requires an independent reference clock. See the [validation report](validation/RESULTS.md) for test conditions, thresholds and failure cases.

After setup, run the same checks on a fresh copy.

```sh
.venv/bin/python -m hawkeye prepare
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m hawkeye benchmark
```

Use `.venv\Scripts\python.exe` for the equivalent commands on Windows. The synthetic benchmark writes its measurements to `data/benchmark.json`. Follow the [research reproduction notes](validation/RESULTS.md) to obtain the EPFL footage from its source.

## Add local footage

1. Open **Workspace → Add footage** and select one recording for each camera. The importer accepts MP4, MOV, AVI and MKV up to 512 MB per file, provided the local decoder can read them. Both cameras should stay fixed and see the same area and activity.
2. Use the preview sliders to find a clear frame. Mark the same four landmarks on one flat ground patch in both views, starting at the same landmark and following the perimeter in the same order. A single shared crossing line is also available.
3. If you know the recorder times, enter the clock shown at the first frame of each clip. Otherwise use **Start each clip at zero** to reconstruct times relative to Camera A’s first frame.
4. Select **Save and analyze**. Choose a matched crossing to compare source frames, or download the paired replay. HawkEye reports **Unresolved** and keeps the source events available if it cannot verify a correction.

Each upload displays its source resolution, nominal frame rate and estimated duration. A local OpenCV check samples the opening, middle and final frames for darkness, excessive brightness and low contrast. The messages help you choose footage and place landmarks. They are advisory and apply to the sampled frames. A clear image can still have little shared activity.

An unresolved run shows how many crossings each camera observed and suggests what to check. When available, use overlapping footage that shows several people taking different paths through the marked area. Previously saved results retain their original evidence. Analyze the case again to apply the revised solver.

The clips are copied into the local data folder and remain on the machine. The solver searches a constant correction of up to ±15 minutes. [Install YOLO11n and ByteTrack before going offline](portable/SETUP.md#person-detection-for-original-footage) to use person detection. Fixed-view motion is available with the core installation and works best against a clear background.

### Command-line import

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

If the timing checks are inconclusive, HawkEye can compare two distinct tracked paths across the projected lines. It requires at least three different lines on each path, eight paired crossings in total, and agreement between the two clock estimates. Each path must predict the crossings on the other. The downloadable evidence report includes both estimates and the source frames.

```sh
.venv/bin/python -m hawkeye import-pair A.mov B.mp4 --start-a 18:00:00 --start-b 17:59:13 --floor --title "Courtyard"
```

## Local evidence tools

In the team’s research workspace, **Archive search · overlap** compares 25 seconds from camera B against 198 seconds from camera A. **Archive search · different-take** uses the same background with unrelated activity. The **Service entrance** simulation is available in the case list.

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
