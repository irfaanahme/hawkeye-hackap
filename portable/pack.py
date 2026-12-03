"""Build the shareable HawkEye ZIP from the local source and original demo clips."""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from hawkeye.__main__ import benchmark
from hawkeye.archive import make_report, verify_run
from hawkeye.demo import DATA, ROOT
from hawkeye.engine import latest_run, read_case, reconstruct


def copy_case(manifest, destination):
    case = read_case(manifest)
    if case["source"] != "synthetic" or case.get("detector", "motion") != "motion":
        raise ValueError(f"Only original simulations can be packaged as examples: {manifest}")
    destination.mkdir(parents=True)
    for camera in case["cameras"]:
        for clip in camera["clips"]:
            source = manifest.parent / clip["file"]
            if source.is_symlink():
                raise ValueError(f"Packaged footage must be stored locally: {source}")
            copy2(source, destination / source.name)
    for filename in ("case.json", "truth.json", "score.json"):
        path = manifest.parent / filename
        if path.is_file():
            copy2(path, destination / filename)
    return destination / "case.json"


def stage_project(bundle):
    bundle.mkdir()
    for filename in ("README.md", "START HERE.txt", "Start HawkEye.cmd", "Start HawkEye.command",
                     "requirements.txt", "requirements-vision.txt", ".gitignore"):
        copy2(ROOT / filename, bundle / filename)
    for name in ("hawkeye", "portable", "submission", "tests", "validation"):
        copytree(ROOT / name, bundle / name, ignore=ignore_patterns(".DS_Store", "__pycache__", "*.pyc"))
    copytree(ROOT / "docs/media", bundle / "docs/media")

    data = bundle / "data"
    for name in ("service-entrance", "annex-holdout", "limited-overlap"):
        copy_case(DATA / "cases" / name / "case.json", data / "cases" / name)
    packaged_lab = DATA / "cases/lab-door-incident/case.json"
    lab = packaged_lab if packaged_lab.exists() else DATA / "research/lab-door/case.json"
    lab_manifest = copy_case(lab, data / "cases/lab-door-incident")
    for name in ("two-hour", "vfr-boundary"):
        copy_case(DATA / "research" / name / "case.json", data / "research" / name)

    if not benchmark(data):
        raise ValueError("The portable demonstration benchmark failed.")
    lab_result = reconstruct(lab_manifest, data)
    if (lab_result["alignment"]["offset"] is None or
            sum(event["event"] == "door_opened" for event in lab_result["events"]) != 1):
        raise ValueError("The lab demo needs a verified alignment and one door opening.")
    for case_id, label in (("service-entrance", "Service entrance"), ("lab-door-incident", "Lab door")):
        result = latest_run(data, case_id)
        run = data / "runs" / case_id / result["run"]
        manifest = data / "cases" / case_id / "case.json"
        if not verify_run(manifest, run, result)["verified"]:
            raise ValueError(f"Saved evidence failed verification: {case_id}")
        with ZipFile(make_report(run, result)) as report:
            report.extractall(bundle / "offline" / label)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "HawkEye-Portable.zip")
    output = parser.parse_args().output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="hawkeye-bundle-", dir=output.parent) as temporary:
        staging = Path(temporary)
        bundle = staging / "HawkEye"
        stage_project(bundle)
        draft = staging / output.name
        with ZipFile(draft, "w", ZIP_DEFLATED, compresslevel=4) as archive:
            for path in sorted(bundle.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(staging))
        draft.replace(output)
    print(output)


if __name__ == "__main__":
    main()
