# HawkEye and the HackAP Campus Vision AI brief

Technical handoff for the team, 1 December 2026. The attached five-page organizer brief defines the engineering requirements. The registration confirmation separately specifies a pitch deck and a one-minute solution video before 9 PM on 3 December. Registration is complete. The brief dates the finals to 6 December. Neither source establishes team selection, judging weights, judge identities or a win probability.

## What applies to every team

Page 1 requires one complete track. A common three-tier pipeline spans pages 1–2. The inputs are digital CCTV streams and archive files. The brief explicitly allows simulated degradation and ordinary MP4/AVI. It expects continuous ingestion and multi-hour batch processing under 240p–480p, erratic 3–8 fps, heavy H.264 compression and variable light. A phone is sufficient to produce original test inputs.

| Tier | What an evaluator can reasonably ask to see | Evidence in HawkEye and current limits |
|---|---|---|
| 1 · Ingest | Decode recordings and live input, handle irregular timing, blur, noise and dropped footage. | OpenCV reads frame timestamps. FFmpeg creates compressed and degraded evaluation inputs. A real-time webcam route indexes crossings, and the archive solver processes two fixed views. Alternating 3/8 fps, missing two-second stretches and two-hour inputs have separate tests. The live demonstration is a single motion feed. Sustained dual-camera live synchronization, dense two-hour YOLO throughput and performance under severe noise remain unverified. |
| 2 · Extract and index | Track entities across views, map zones, persist tracks, coordinates and visual embeddings. | Real-video mode runs local YOLO11n and ByteTrack. Shared ground-line crossings link evidence across views. Optional four-point calibration compensates for perspective. SQLite stores event IDs, timestamps and bounding boxes. A real indoor archive produced 254 normalized 256-dimensional crop vectors. Vectors support later appearance comparison. The clock solver uses timing, direction and optionally crossing position. Anonymous track IDs can fragment across occlusions or clip boundaries. |
| 3 · Ask and verify | Use natural language to retrieve results, with a camera, timestamp and bounding box or crop for every supported factual answer. Unsupported assertions incur a penalty. | Local Llama 3.2 3B translates supported language into validated filters. Parameterized SQL and deterministic code select and count events. The door query uses explicit rules to relate sightings to a detected opening. Reviewers can open a source frame, crop, original clip or offline evidence report. A missing recording leaves a gap. Broader, unconstrained descriptions of what happened still require human review. |

## All seven tracks and the engineering trade-offs

| Brief pages and track | What the brief actually asks for | Demonstration opportunity and main hurdle |
|---|---|---|
| 2 · Zone occupancy and headcount | Maintain timestamp, zone, current occupancy, entries and exits. Answer the peak Block B occupancy and busiest door over a historical interval. Simulate 352×288 at 5 fps, 256 kb/s and a one-second dropout per ten seconds. | The count is easy to verify at a door. Loitering, choke points, bright/dark entrances and missed exits compound into a wrong total over time. A credible comparison needs independent counts for each zone. |
| 2–3 · Anonymous person tracking | Recover repeat visits, corridor transitions and dwell using body geometry, clothing and travel plausibility, with strictly no facial biometrics. Blur face detail and mask 30% of corridors. | A return visit makes a memorable reveal. Under-60-pixel people, changed jackets and 15–30-second occlusions make confident reassociation difficult to defend. Requires independently labelled visits. |
| 3 · Object discovery and lineage | Accept an object image crop and trace origin, coordinates, movement, handlers, dwell and final placement. Simulate directional motion blur and nonuniform stretching from 720×480 to 1280×720. | A judge can pick an object and follow it. Small objects carried behind people can disappear completely. An invented handoff would undermine the entire account. Ground truth must cover each transfer. |
| 3–4 · Anomaly detection | Index and alert on loitering, repeated reversals and after-hours entry. The example asks who lingered over three minutes near a server room from 10 PM to 5 AM. Simulate monochrome grain, radial glare and 3 fps. | The alert can cite the triggering sequence. Branches, headlights, cast shadows, track breaks and large frame-to-frame jumps can all trigger misleading alerts. Testing needs both genuine patterns and long uneventful nighttime negatives. |
| 4 · Density and congestion | Use top-down metric coordinates, density and mean transit speeds to find crowding and average delays. Stress perspective, uneven shadows and mixed 70°/20° views with projective transforms. | Heatmaps read well across a room. An attractive heatmap can still give the wrong speed or delay. Reliable scale, visible feet and a defensible baseline for delay are essential. |
| 4–5 · Vehicle re-identification | Link gate and road sightings using type, color, body shape, roof details and plates where legible. Simulate white-out plates, steep views, 1080p/360p mismatch and directional blur. | Following a white open-bed pickup after 8 PM is intuitive. Similar vehicles in different light become hard negatives. Requires labelled footage of the same and different vehicles across views. |
| 5 · Incident timeline reconstruction | Recover a single chronological incident record across independent DVR clocks, fragmented clips and opposing green/warm casts. Shift filenames and embedded metadata independently by recorder up to ±5 minutes and simulate two-second gaps. The separate +4/−11 minute example creates a 15-minute difference. Export reconciled time, entity, event type and camera. | A judge can introduce a hidden shift, watch the order change, inspect both frames and check a measured error. Repeated motion can create a convincing false match. Sparse or disjoint observations may contain too little evidence to synchronize. Independent early and late reference moments let us score the answer. |

**Decision. Keep Problem 7.** Its strongest advantage for this team is that a judge can challenge the result in the room. Change one recorder clock, keep the footage identical, run reconstruction and compare against an independently held answer. A second, unrelated take tests whether HawkEye knows when it lacks evidence. That is a stronger demonstration of engineering judgment than adding another track. Page 5 lists alternative software families for detection, appearance features, video processing, storage and language. Those are suggestions. The outputs and evidence policy are the requirements.

## What is demonstrated as of 1 December

| Check | Measured outcome | What it establishes |
|---|---|---|
| Original service-entrance demonstration | +46.985 s for an injected +47 s. Correct order rose from 46/95 to 95/95 eligible cross-camera event pairs. Pairs within 0.75 s were excluded. | The central before-and-after reveal is measurable on generated footage. |
| Lab door and hallway | +74.977 s for +75 s, seven paired crossings. Door opening at 20:03:34.600 on A versus 20:03:34.500 in the simulation. Seven anonymous hallway tracks from 37 sightings. | A visibly moving calibrated door and hallway presence can support both clauses of the organizers’ sample question. The hallway camera recorded 44 of the requested 600 seconds. Evidence outside the recording is unknown. A track count can differ from a headcount. |
| Full ±15 minute boundary | An alternating 3/8 fps file pair with blur, strong opposing casts and compressed H.264 recovered +900 s from six paired crossings. The evidence straddled the search limit. Positive and negative limits and clearly out-of-range cases have regression tests. | Fixed a failure caused by timestamp sampling at the edge of the search. One artificial pair does not establish accuracy on all CCTV. |
| Long batch | Two H.264 352×288, 3 fps files of 7,200 s each. 43,200 decoded frames in total. +46.933 s for +47 s, five matches, about 47 s processing on this machine. | The motion pipeline processed the full duration. Almost all frames were quiet. This measures neither a crowded two-hour archive nor the YOLO processing rate. |
| Real research recordings | The indoor lab recovered −82.967 s for −83 s. Two terrace pairs recovered within 0.083 s of truth. One 25 s clip in a 198 s archive recovered +37.916 s for +37.750 s. | Local pretrained person detection and the solver work in several fixed-camera views. The indoor scene was used in development. Several trials share geometry and should not be counted as independent deployments. |
| Where it fails | Across 44 additional real overlapping single-line trials, seven met the 0.55 s tolerance, one missed it and 36 remained unresolved. A separate campus geometry also stayed unresolved on genuine overlap. A seeded event-only stress set produced three false alignments in 5,000 unrelated pairs. | Arbitrary unseen footage is the principal risk. Plenty of distinct shared activity, a marked ground plane and inspecting evidence matter. A solver-only false-match rate cannot be promoted as a camera-system accuracy figure. |

All 27 automated tests and all four bundled benchmark cases passed. Through the running web service, the lab question used the local Llama and SQLite, and its offline ZIP contained 52 chronological rows with the four specified columns and all 22 cited crops. A separate live check sent JPEG frames through the same ingest route as the webcam and retrieved a crossing and its crop from the resulting session. The deterministic query fallback handled that live request. This exercised the transport and evidence path using generated frames.

The first camera defines the reference clock. If both cameras are an hour wrong, the relative chronology can still be correct. Claiming an actual civil time requires a trusted time reference. Presently the solver handles two fixed views and a constant shift within 15 minutes. The door recognizer needs a fixed view and visually distinct closed/open reference images. A hidden opening, a camera with no overlap or a camera that moves during the recording may leave the question unresolved.

## Reproduce and inspect

From the project root, the following commands run the local checks.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m hawkeye benchmark
.venv/bin/python validation/lab_incident.py
.venv/bin/python validation/long_archive.py
.venv/bin/python validation/vfr_boundary.py
.venv/bin/python -m hawkeye verify lab-door-incident
```

The field scorer and importer are documented in [the project README](../README.md). Original scores, earlier false matches and test construction are in [the validation history](RESULTS.md).
