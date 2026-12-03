# HawkEye setup and source guide

The first-run launchers fetch a checksum-verified [uv release](https://github.com/astral-sh/uv/releases/tag/0.13.10). They create a Python 3.12 environment, install the hashed core dependencies listed in `requirements-core.txt`, and open a loopback-only web server. The project directory holds the environment and the setup cache. Run the launcher again to start and use Ctrl+C in its terminal to stop.

## Manual setup

If automatic setup is blocked and Python 3.12 is already installed, open a terminal in the extracted folder. These commands use Python's standard environment and package installer. An initial package download is required.

**Windows Command Prompt**

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r portable\requirements-core.txt
.venv\Scripts\python.exe -m portable.launch
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r portable/requirements-core.txt
.venv/bin/python -m portable.launch
```

If OpenCV reports missing DLLs on Windows, check the [OpenCV installation notes](https://pypi.org/project/opencv-python/). They link to the [Microsoft Visual C++ runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) and explain the Media Feature Pack requirement for Windows N. If Linux reports missing OpenGL or display libraries, use your desktop distribution's OpenGL packages. The team’s separate portable bundle includes an MP4 and HTML evidence reports for offline review.

## Person detection for original footage

Use the OS command below with a working internet connection. Ultralytics downloads the official model on the first call. Review [Ultralytics licensing](https://www.ultralytics.com/license) if you intend to redistribute a modified product or deploy it commercially.

**Windows Command Prompt**

```bat
.runtime\uv.exe pip install --python .venv\Scripts\python.exe -r requirements-vision.txt
.venv\Scripts\python.exe -c "from pathlib import Path; from shutil import copy2; from ultralytics import YOLO; p=Path('data/yolo11n.pt'); p.exists() or copy2(YOLO('yolo11n.pt').ckpt_path, p)"
```

**macOS or Linux**

```sh
UV="$(find .runtime -path '*/uv-*/uv' -type f -print -quit)"
"$UV" pip install --python .venv/bin/python -r requirements-vision.txt
.venv/bin/python -c "from pathlib import Path; from shutil import copy2; from ultralytics import YOLO; p=Path('data/yolo11n.pt'); p.exists() or copy2(YOLO('yolo11n.pt').ckpt_path, p)"
```

For a manually created environment, use its Python with `-m pip install -r requirements-vision.txt` for the first command. If your Linux machine uses CPU-only PyTorch, start by selecting the CPU installation instructions from [PyTorch](https://pytorch.org/get-started/locally/).

In the running app, open **Workspace → Add footage** and follow the [two-camera setup](../README.md#add-local-footage). The importer selects YOLO11n with ByteTrack when the dependencies and local weights are available. Use `.venv\Scripts\python.exe` in place of `.venv/bin/python` for the README’s CLI examples on Windows. The complete field procedure is in [the validation brief](../validation/BRIEF_REVIEW.md).

## What travels in the team’s portable bundle

- Source, frontend, tests, documentation and the 60-second demo video.
- Four original simulated app cases with their playable clips, saved runs and evidence. The variable-frame-rate and two-hour stress clips and their scores are under `data/research/`.
- Research benchmark notes and reproduction scripts. EPFL footage, real-image crops, local webcam history, model weights and the original machine's environments stay with their respective sources. Obtain the EPFL originals from the [CVLab research page](https://www.epfl.ch/labs/cvlab/data/data-pom-index-php/) and follow the README to reproduce those cases.
- To rebuild the ZIP from a working workspace with the demonstration media, run `python -m portable.pack` with the core dependencies available. This packaging command expects the team's demo exports and generated research cases.
