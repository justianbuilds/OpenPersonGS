#!/usr/bin/env python3
"""Verify static 3DGS delivery artifacts: PLY integrity, full video decode, viewer payloads, and sweep proofs."""
import argparse
import base64
import hashlib
import json
import re
import subprocess
import zlib
from fractions import Fraction
from html.parser import HTMLParser
from pathlib import Path

from gaussian_ply import check_ply, digest, require


def run(args):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    require(not p.returncode and not p.stderr.strip(), f"{args[0]} failed: {p.stderr.strip()[:480]}")
    return p.stdout


def check_video(path):
    info = run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
        "-show_entries", "stream=codec_name,width,height,pix_fmt,nb_frames,avg_frame_rate,duration",
        "-of", "json", str(path),
    ])
    streams = json.loads(info).get("streams", [])
    require(len(streams) == 1, "No primary video stream found")
    stream = streams[0]
    require(stream.get("width", 0) > 0 and stream.get("height", 0) > 0, "Invalid video dimensions")
    log = run([
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file",
        "-i", str(path), "-map", "0:V:0", "-fps_mode", "passthrough",
        "-progress", "pipe:1", "-f", "null", "-",
    ])
    progress = dict(line.split("=", 1) for line in log.splitlines() if "=" in line)
    decoded = int(progress.get("frame", 0))
    require(progress.get("progress") == "end" and decoded > 0, "Video did not decode cleanly to EOF")
    declared = stream.get("nb_frames")
    if declared not in (None, "N/A"):
        require(decoded == int(declared), f"Declared {declared} frames, decoded {decoded} frames")
    return dict(stream, decoded_frames=decoded)


class Reference(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = self.done = False
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "dialog" and dict(attrs).get("id") == "original":
            self.active = True
        if self.active and tag == "img":
            self.images.append(dict(attrs).get("src") or "")

    def handle_endtag(self, tag):
        if tag == "dialog" and self.active:
            self.done, self.active = True, False


def check_reference(path, sha):
    parser = Reference()
    with path.open(encoding="utf-8-sig") as page:
        while not parser.done:
            chunk = page.read(1 << 20)
            if not chunk:
                break
            parser.feed(chunk)
    require(parser.done and len(parser.images) == 1, "Expected standard single-file viewer with dialog#original image")
    prefix, _, payload = parser.images[0].partition(",")
    require(re.fullmatch(r"data:image/[\w.+-]+;base64", prefix, re.I), "Embedded original image is not valid base64")
    raw = base64.b64decode("".join(payload.split()), validate=True)
    require(hashlib.sha256(raw).hexdigest() == sha, "Embedded viewer reference bytes differ from --source")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    proof_keys = ("subject", "sweep", "build", "viewer_review")
    paths = ("ply", "before", "orbit", "orbit_hq", "compare", "viewer", "source", "probes", "site_build", "site_review") + proof_keys
    for name in paths:
        p.add_argument("--" + name.replace("_", "-"), type=Path, required=name in ("ply", "orbit"))
    p.add_argument("--report", type=Path, help="Write JSON report to a fresh path (refuses overwrite)")
    p.add_argument("--quat-tol", type=float, default=1e-4, help="Max quaternion unit-norm error (default 1e-4)")
    args = p.parse_args()
    linked = any(getattr(args, k) for k in proof_keys + ("probes", "site_build", "site_review"))
    if bool(args.site_build) != bool(args.site_review):
        p.error("Overview verification requires both --site-build and --site-review")
    if linked and not all(getattr(args, k) for k in proof_keys + ("viewer", "source")):
        p.error("Cross-verification requires --subject --sweep --build --viewer-review --viewer --source")
    if not 0 < args.quat_tol < 1:
        p.error("--quat-tol must be strictly between 0 and 1")
    report = dict(
        files={},
        videos={},
        errors=[],
        viewer_source="not_checked",
        proof=None,
        scope="Checks PLY integrity, full stream decode, and cryptographic cross-bindings; visual inspection still required.",
    )
    for name in paths:
        path = getattr(args, name)
        if path is None:
            continue
        try:
            path = path.expanduser().resolve(strict=True)
            require(path.is_file() and path.stat().st_size > 0, "Expected non-empty local file")
            report["files"][name] = dict(path=str(path), size=path.stat().st_size, sha256=digest(path))
            if name in ("ply", "before"):
                report[name] = check_ply(path, args.quat_tol)
            elif name in ("orbit", "orbit_hq", "compare"):
                report["videos"][name] = check_video(path)
        except (OSError, ValueError, OverflowError, RuntimeError) as exc:
            report["errors"].append(f"{name}: {exc}")
    if args.source and args.viewer:
        files = report["files"]
        report["viewer_source"] = "failed"
        if "source" in files and "viewer" in files:
            try:
                check_reference(Path(files["viewer"]["path"]), files["source"]["sha256"])
                report["viewer_source"] = "matched"
            except (OSError, ValueError) as exc:
                report["errors"].append(f"viewer_source: {exc}")
    if args.orbit_hq and not report["errors"]:
        try:
            a, b = (report["videos"][k] for k in ("orbit", "orbit_hq"))
            require(
                b["width"] > a["width"] and a["width"] * b["height"] == b["width"] * a["height"],
                "High-res orbit aspect ratio or resolution does not match standard orbit",
            )
            require(
                a["decoded_frames"] == b["decoded_frames"]
                and Fraction(a["avg_frame_rate"]) == Fraction(b["avg_frame_rate"]),
                "Dual-resolution orbit videos differ in frame count or FPS",
            )
        except (KeyError, ValueError, ZeroDivisionError) as exc:
            report["errors"].append(f"orbit_hq: {exc}")
    if linked and not report["errors"]:
        try:
            from release_proof import check
            report["proof"] = check(report)
        except (OSError, EOFError, KeyError, TypeError, AttributeError, IndexError, ValueError, ImportError, zlib.error) as exc:
            report["errors"].append(f"Cross-verification failed: {exc}")
    code = 2 if report["errors"] else int(bool((report["proof"] or {}).get("review")))
    report.update(status=["pass", "review", "fail"][code], exit_code=code)
    if args.report:
        try:
            with args.report.expanduser().open("x", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        except OSError as exc:
            report["errors"].append(f"Could not write report: {exc}")
            report.update(status="fail", exit_code=2)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
