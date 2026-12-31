#!/usr/bin/env python3
"""Atomic 8-stage state machine and SHA-256 evidence tracker for single-photo 3DGS projects."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import time

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def lock_exclusive(handle):
    """Block until this process holds an exclusive lock on the open project lock file."""
    if sys.platform != "win32":
        fcntl.flock(handle, fcntl.LOCK_EX)
        return
    # msvcrt.locking only locks existing bytes and gives up after ~10 s, so ensure one byte exists and retry.
    if handle.seek(0, os.SEEK_END) == 0:
        handle.write("\0")
        handle.flush()
    while True:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            time.sleep(0.1)

STAGES = {
    "input": "Inspect input photo, lock scope, identity anchors, and inferred boundaries",
    "turn": "Validate fixed-camera 360-degree self-rotation video (no identity drift or reverse turns)",
    "camera": "Validate foreground alpha masks, open-arc calibration, seam gap, and holdout coverage",
    "base": "Inspect raw base PLY geometry, dewarp non-rigid limb drift, and clear silhouette ghosting",
    "views": "Render multi-view geometry guides, run optical-flow registration, and curate valid views",
    "refine": "Perform guarded zone-by-zone refinement and compare before/after on prior failure frames",
    "sweep": "Run 1,080-view multi-elevation gsplat QA sweep plus component and seam-motion probes",
    "release": "Verify PLY, orbit videos, standalone offline viewer hashes, and release notes",
}


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def fingerprint(root, name):
    p = (root / name).resolve()
    if (
        root not in p.parents
        or not p.is_file()
        or not p.stat().st_size
        or p.name in (".lock", "project.json")
    ):
        raise ValueError(f"Expected a non-empty regular file inside project root: {name}")
    digest = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(2**20), b""):
            digest.update(chunk)
    return {"file": str(p.relative_to(root)), "sha256": digest.hexdigest(), "bytes": p.stat().st_size}


def save(root, data):
    with tempfile.NamedTemporaryFile("w", dir=root, delete=False, encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, root / "project.json")


def init(args):
    from PIL import Image
    src = args.image.expanduser().resolve(strict=True)
    with Image.open(src) as im:
        w, h = im.size
        fmt = im.format
        exif = im.getexif().get(274, 1)
        frames = getattr(im, "n_frames", 1)
        if frames != 1:
            raise ValueError("Input must be a single static image")
        im.load()
    ident = hashlib.sha256(src.read_bytes()).hexdigest()
    task = "p" + dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + ident[:8] + "-" + secrets.token_hex(3)
    default_base = Path(os.environ.get("PORTRAIT_3DGS_HOME", Path.cwd() / "projects"))
    root = (args.root or (default_base / task)).expanduser().resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for d in ("source", "logs", "previews", "calibration", "versions", "delivery"):
        (root / d).mkdir()
    copy = root / "source" / ("original" + src.suffix.lower())
    shutil.copyfile(src, copy)
    image = fingerprint(root, copy)
    if image["sha256"] != ident:
        raise ValueError("Source image changed during copy; re-initialize in a new directory")
    image.update(width=w, height=h, format=fmt, exif_orientation=exif)
    meta = {
        "task": task,
        "source_sha256": ident,
        "scope": args.scope,
        "visible": [],
        "inferred": [],
        "lock": [],
        "risk_views": [],
        "modules": {},
        "camera": {},
        "keypoints": {},
        "source_transform": {},
        "resources": {},
        "jobs": {
            "turnaround": f"runs/turnaround/{task}",
            "gsplat": f"runs/gsplat/{task}",
        },
    }
    (root / "subject.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    state = {
        "schema": 1,
        "task": task,
        "created": now(),
        "source": image,
        "accepted": {},
        "events": [],
        "state": "ready",
        "active_job": None,
    }
    save(root, state)
    return root, state


def brief(root):
    return json.loads((root / "subject.json").read_text(encoding="utf-8"))


def confirm_input(root):
    data = brief(root)
    scope = data.get("scope")
    if scope not in ("full", "bust", "head"):
        raise ValueError("Set subject.json 'scope' to 'full', 'bust', or 'head' after visual check ('auto' is pending)")
    for key in ("visible", "lock"):
        values = data.get(key)
        if not isinstance(values, list) or not any(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f"Populate subject.json '{key}' with non-empty strings before passing input")
    return scope


def next_stage(state):
    return next((k for k in STAGES if k not in state["accepted"]), None)


def problems(root, state, until=None):
    missing = []
    if fingerprint(root, state["source"]["file"]) != {k: state["source"][k] for k in ("file", "sha256", "bytes")}:
        raise ValueError("Source image no longer matches registered SHA-256; restore original or init a new project")
    subject = brief(root)
    if subject["task"] != state["task"] or subject["source_sha256"] != state["source"]["sha256"]:
        raise ValueError("subject.json task or source_sha256 does not match project.json")
    for stage in STAGES:
        if stage == until:
            break
        if stage in state["accepted"]:
            event = state["events"][state["accepted"][stage]]
            if stage == "input" and event.get("scope") != subject.get("scope"):
                missing.append(["input", "subject scope changed after input approval; restore or rewind to input"])
            for item in event["evidence"]:
                try:
                    if fingerprint(root, item["file"]) == item:
                        continue
                except (ValueError, OSError):
                    pass
                missing.append([stage, item["file"]])
    return missing


def accepted_version(root, s, mismatch):
    """Select the active version solely from valid accepted events—never by directory name or mtime."""
    if mismatch:
        return None
    events = [
        (stage, s["events"][s["accepted"][stage]]["evidence"])
        for stage in ("release", "sweep", "refine")
        if stage in s["accepted"]
    ]
    if not events:
        return None
    stage, evidence = events[0]
    result = dict(stage=stage, model=None, subject=None, index=None, warnings=[])
    snapshot = None
    for _, items in events:
        candidates = {}
        for item in items:
            path = Path(item["file"])
            if path.suffix != ".json" or not path.stem.startswith("subject"):
                continue
            try:
                spec = json.loads((root / path).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (
                isinstance(spec, dict)
                and spec.get("task") == s["task"]
                and spec.get("camera")
                and spec.get("scope") == s["events"][s["accepted"]["input"]].get("scope")
                and spec.get("source_sha256") == s["source"]["sha256"]
            ):
                candidates[item["sha256"]] = (item, spec)
        if len(candidates) > 1:
            result["warnings"].append("Multiple subject snapshots in the same stage; disambiguate via model hash")
            return result
        if candidates:
            snapshot, spec = next(iter(candidates.values()))
            result["subject"] = snapshot["file"]
            break
    if not snapshot:
        result["warnings"].append("No accepted camera snapshot found; verify from logs instead of reusing old cameras")
        spec = {}
    elif fingerprint(root, "subject.json")["sha256"] != snapshot["sha256"]:
        result["warnings"].append("Root subject.json differs from accepted snapshot; verify against frozen snapshot")
    modules = spec.get("modules") or {}
    versions = modules.get("versions") if isinstance(modules, dict) else None
    wanted = versions.get("B_sha256") if isinstance(versions, dict) else None
    eligible = events[:1] if stage == "release" else events
    for _, items in eligible:
        models = [i for i in items if i["file"].lower().endswith(".ply")]
        if models:
            if wanted:
                models = [i for i in models if i["sha256"] == wanted]
            if len(models) == 1:
                result["model"] = models[0]
            break
    if not result["model"]:
        result["warnings"].append("Could not uniquely match accepted PLY; verify model hash and evidence list")
    elif stage == "release":
        page = str(Path(result["model"]["file"]).with_name("index.html"))
        if any(i["file"] == page for i in evidence):
            result["index"] = page
    return result


def summary(root, s, mismatch):
    stage = next_stage(s)
    try:
        scope = brief(root).get("scope")
    except (OSError, ValueError, AttributeError):
        scope = None
    approved = s["events"][s["accepted"]["input"]].get("scope") if "input" in s["accepted"] else None
    return dict(
        root=str(root),
        task=s["task"],
        source=s["source"],
        state=s["state"],
        scope=scope,
        approved_scope=approved,
        accepted=list(s["accepted"]),
        stage=stage,
        work=STAGES.get(stage),
        accepted_version=accepted_version(root, s, mismatch),
        active_job=s["active_job"],
        changed_or_missing=mismatch,
        pending_hold=(
            next((e for e in reversed(s["events"]) if e["op"] in ("hold", "lost")), None)
            if s["state"] == "hold"
            else None
        ),
        last_event=(s["events"] or [None])[-1],
    )


def record(root, s, a):
    current = next_stage(s)
    active = s["active_job"]
    if not a.note.strip():
        raise ValueError("Provide a non-empty --note describing observations or next step")
    if a.op != "rewind" and current != a.stage:
        raise ValueError(f"Current stage is '{current}'; run status before operating on '{a.stage}'")
    if a.op in ("resume", "rewind", "start") and a.exit_code is not None:
        raise ValueError("start, resume, and rewind do not accept --exit-code")
    if a.op != "start" and a.job and (not active or active["name"] != a.job):
        raise ValueError("Provided --job does not match active_job")
    scope = None
    if a.op == "pass" and current == "input":
        scope = confirm_input(root)
        if "subject.json" not in a.evidence:
            a.evidence.append("subject.json")
    if a.op == "rewind":
        if a.stage not in s["accepted"] or active:
            raise ValueError("Can only rewind to an already accepted stage with no active job")
        for k in list(STAGES)[list(STAGES).index(a.stage):]:
            s["accepted"].pop(k, None)
        s["state"] = "ready"
    elif a.op == "resume":
        if s["state"] != "hold":
            raise ValueError("Only a held stage can be resumed")
        s["state"] = "running" if active else "ready"
    elif a.op == "start":
        if active or s["state"] != "ready":
            raise ValueError("A job is already active or stage is on hold")
        if not a.job or not re.fullmatch(r"[A-Za-z0-9_.-]+", a.job):
            raise ValueError("Specify a unique alphanumeric --job session name")
        if any(e.get("job") == a.job and e["op"] == "start" for e in s["events"]):
            raise ValueError("Job name already used; pick a fresh job tag")
        s["active_job"] = {"name": a.job, "note": a.note, "at": now()}
        s["state"] = "running"
    elif a.op == "lost":
        if not active or active["name"] != a.job or a.exit_code is not None or not a.evidence:
            raise ValueError("lost requires the active --job name, no exit code, and on-site recovery --evidence")
        s["active_job"] = None
        s["state"] = "hold"
    elif a.op == "hold":
        if active and a.exit_code is not None:
            if a.job != active["name"]:
                raise ValueError("Provide matching --job to close the active job record")
            s["active_job"] = None
        s["state"] = "hold"
    elif a.op in ("pass", "finish"):
        if active and (a.job != active["name"] or a.exit_code != 0):
            raise ValueError("Active job requires matching --job and --exit-code 0; use hold for failures")
        if a.exit_code not in (None, 0):
            raise ValueError("Non-zero exit code cannot pass")
        if not a.evidence:
            raise ValueError("Specify at least one project-relative --evidence file")
        if a.op == "finish":
            if not active:
                raise ValueError("finish only closes a running sub-job")
            if s["state"] != "hold":
                s["state"] = "ready"
        else:
            if s["state"] == "hold":
                raise ValueError("Stage is on hold; record resume after resolving the issue")
            s["accepted"][current] = len(s["events"])
            s["state"] = "ready" if next_stage(s) else "done"
        s["active_job"] = None
    evidence = [fingerprint(root, x) for x in a.evidence]
    if a.op == "pass" and current != "input" and all(
        item["file"] in ("subject.json", s["source"]["file"]) for item in evidence
    ):
        raise ValueError("Stage pass requires new stage-specific evidence beyond subject.json / source image")
    for i, item in enumerate(evidence):
        if item["file"] == "subject.json":
            snapshot = root / "logs" / ("subject-" + item["sha256"] + ".json")
            if not snapshot.exists():
                with snapshot.open("xb") as target:
                    target.write((root / "subject.json").read_bytes())
            evidence[i] = fingerprint(root, snapshot)
            if evidence[i]["sha256"] != item["sha256"]:
                raise ValueError("Frozen subject snapshot hash mismatch")
    e = {"at": now(), "stage": a.stage, "op": a.op, "note": a.note, "evidence": evidence}
    if scope:
        e["scope"] = scope
    if a.job:
        e["job"] = a.job
    if a.exit_code is not None:
        e["exit_code"] = a.exit_code
    s["events"].append(e)
    save(root, s)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="op", required=True)
    initp = sub.add_parser("init", help="Register a single input photo in an isolated project directory")
    initp.add_argument("image", type=Path)
    initp.add_argument("--scope", choices=("auto", "full", "bust", "head"), default="auto")
    initp.add_argument("--root", type=Path, help="Unused destination project directory")
    for op in ("status", "start", "finish", "pass", "hold", "resume", "rewind", "lost"):
        sp = sub.add_parser(op)
        sp.add_argument("project", type=Path)
        if op != "status":
            sp.add_argument("stage", choices=STAGES)
            sp.add_argument("--note", required=True)
            sp.add_argument("--evidence", nargs="+", default=[])
            sp.add_argument("--job")
            sp.add_argument("--exit-code", type=int)
    a = p.parse_args()
    if a.op == "init":
        root, s = init(a)
        issues = []
    else:
        root = a.project.expanduser().resolve(strict=True)
        if not (root / "project.json").is_file():
            raise ValueError("Missing project.json; initialize a new project or point to an existing root")
        with (root / "project.json").open() if a.op == "status" else (root / ".lock").open("a") as lock:
            if a.op != "status":
                lock_exclusive(lock)
            s = json.loads((root / "project.json").read_text(encoding="utf-8"))
            try:
                issues = problems(root, s, a.stage if a.op == "rewind" else None)
            except (OSError, ValueError, KeyError) as exc:
                if a.op not in ("status", "hold", "finish", "lost"):
                    raise
                issues = [["input", str(exc)]]
            if issues and a.op not in ("status", "finish", "hold", "lost"):
                raise ValueError(f"Accepted evidence changed; restore or rewind from earliest stage: {issues[0]}")
            if a.op != "status":
                record(root, s, a)
    print(json.dumps(summary(root, s, issues), ensure_ascii=False, indent=2))
    return int(bool(issues))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, IndexError, ImportError) as exc:
        print(f"Project command failed: {exc}", file=sys.stderr)
        sys.exit(2)
