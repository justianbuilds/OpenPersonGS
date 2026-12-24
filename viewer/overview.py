#!/usr/bin/env python3
"""Build an offline dual-version A/B comparison showcase page (index.html) referencing local delivery assets."""
import argparse
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote

from PIL import Image

HERE = Path(__file__).resolve().parent


def require(cond, note):
    if not cond:
        raise ValueError(note)


def digest(p):
    h = sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def finite(x):
    return isinstance(x, (float, int)) and not isinstance(x, bool) and math.isfinite(x)


def info(p):
    command = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,codec_name,pix_fmt,avg_frame_rate:format=duration",
        "-of", "json", p,
    ]
    doc = json.loads(subprocess.check_output(command))
    s = doc["streams"][0]
    duration = float(doc["format"]["duration"])
    require(finite(duration) and duration > 0 and s["width"] and s["height"], f"Invalid media file: {p.name}")
    return dict(
        width=s["width"],
        height=s["height"],
        duration=duration,
        codec=s["codec_name"],
        fps=s["avg_frame_rate"],
        pix_fmt=s["pix_fmt"],
    )


def image(p):
    with Image.open(p) as im:
        size = im.size
        im.verify()
    return size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("delivery", type=Path, help="Delivery directory containing media and viewer artifacts")
    parser.add_argument("--build", type=Path, required=True, help="Viewer build.py --log manifest JSON")
    parser.add_argument("--title", help="Showcase title (defaults to viewer title)")
    parser.add_argument("--caption", help="Short subtitle shown in hero header")
    parser.add_argument("--limit", action="append", help="Additional observed limitation note (repeatable)")
    parser.add_argument("--notes", default="review-notes.md", help="Delivery review notes filename (default: review-notes.md)")
    parser.add_argument("--subject", type=Path, default=HERE.parent / "subject.json")
    parser.add_argument("--log", type=Path, help="Save overview build manifest JSON")
    parser.add_argument("--output", default="index.html", help="Output HTML filename inside delivery directory")
    a = parser.parse_args()
    folder = a.delivery.expanduser().resolve()
    require(Path(a.output).name == a.output and a.output.endswith(".html"), "Output must be a plain .html filename inside delivery")
    dest = folder / a.output
    require(not dest.exists(), "Overview HTML already exists; pass a new --output filename")
    if a.log:
        require(not a.log.exists() and a.log.resolve() != dest, "Log path already exists or collides with output")
    build = json.loads(a.build.read_text(encoding="utf-8"))
    config = build["config"]
    subject = json.loads(a.subject.read_text(encoding="utf-8"))
    require(config["source"]["sha256"] == subject["source_sha256"] and config["task"] == subject.get("task"), "Viewer build does not match subject.json")
    viewer = build["output"]["name"]
    require(Path(viewer).name == viewer and viewer.endswith(".html"), "Invalid viewer filename in build manifest")
    inputs = [viewer, "model.ply", "poster.jpg", "orbit.mp4", "compare.mp4", "same.png", "chapters.json", a.notes]
    paths = {}

    def add(name):
        p = folder / name
        require(p.is_file() and p.stat().st_size > 0, f"Missing required delivery file: {name}")
        paths[name] = dict(bytes=p.stat().st_size, sha256=digest(p))
        return p

    for name in inputs:
        add(name)
    require(paths[viewer]["sha256"] == build["output"]["sha256"], "Viewer HTML hash differs from build log")
    models = config["models"]
    require(len(models) == 2, "Overview showcase requires a dual-model (A/B) viewer build")
    require(paths["model.ply"]["sha256"] == models[1]["sha256"], "model.ply does not match model B in viewer")
    expected = subject.get("modules", {}).get("versions", {}).get("B_sha256")
    require(not expected or expected == models[1]["sha256"], "subject.json B_sha256 points to a different model")
    orbit = info(folder / "orbit.mp4")
    compare = info(folder / "compare.mp4")
    poster = image(folder / "poster.jpg")
    image(folder / "same.png")
    masters = []
    if (folder / "orbit-4k.mp4").is_file():
        high = info(add("orbit-4k.mp4"))
        require(
            high["width"] * orbit["height"] == high["height"] * orbit["width"]
            and high["width"] > orbit["width"]
            and abs(high["duration"] - orbit["duration"]) < 0.05,
            "orbit-4k.mp4 aspect ratio or duration disagrees with orbit.mp4",
        )
        masters.append(("orbit-4k.mp4", f"4K Orbit {high['width']} x {high['height']}"))
    if (folder / "portrait-4k.png").is_file():
        w, h = image(add("portrait-4k.png"))
        masters.append(("portrait-4k.png", f"4K Still {w} x {h}"))
    chapters = json.loads((folder / "chapters.json").read_text(encoding="utf-8"))
    require(isinstance(chapters, list) and chapters, "chapters.json must be a non-empty list")
    keys = {"front", "back"} | {d["key"] for d in config["camera"]["details"]}
    sections = []
    last = 0
    seen = set()
    for entry in chapters:
        k = entry["key"]
        require(isinstance(k, str) and re.fullmatch(r"[\w.-]+", k) and k not in (".", ".."), "Invalid chapter key")
        require(isinstance(entry["label"], str) and entry["label"].strip(), "Missing chapter label")
        require(all(finite(entry[x]) for x in ("t", "duration", "yaw", "pitch")), "Invalid chapter timing or angle")
        start = entry["t"]
        require(
            k not in seen and start >= 0 and entry["duration"] > 0 and abs(start - last) < 0.045
            and start + entry["duration"] <= compare["duration"] + 0.12,
            f"Chapter gap, overlap, or out-of-range timing at: {k}",
        )
        seen.add(k)
        last = start + entry["duration"]
        record = {x: entry[x] for x in ("key", "t", "duration", "yaw", "pitch", "label")}
        if entry.get("note"):
            record["note"] = str(entry["note"])
        for letter in ("A", "B"):
            name = f"ab/{k}-{letter}.jpg"
            w, h = image(add(name))
            require(w == h and w == record.get("size", w), f"{name} must be matching square A/B stills")
            record["size"] = w
            record[letter] = quote(name)
        record["href"] = quote(viewer)
        target = "front" if k == "full" and k not in keys else k
        require(target in keys and abs(record["pitch"]) < 90, f"Chapter key lacks matching 3D camera: {k}")
        record["target"] = target
        record["href"] += f"#{quote(target)}?yaw={record['yaw']}&pitch={record['pitch']}"
        sections.append(record)
    require(abs(last - compare["duration"]) < 0.12, "Final chapter does not cover end of compare.mp4")
    title = (a.title or config.get("title") or "3DGS Portrait").strip()
    labels = config["labels"]
    caption = a.caption or "Single-photo 3D Gaussian Splatting turntable and same-camera A/B close-up inspection."
    inferred = [s.strip() for s in subject.get("inferred", []) if isinstance(s, str) and s.strip()]
    limits = ["Static 3D Gaussian Splatting model: freely rotatable camera, fixed pose (no skeletal animation yet)."]
    if inferred:
        limits.append("Not directly visible in the single source photo (inferred): " + "; ".join(inferred) + ".")
    else:
        limits.append("Rear and self-occluded regions are inferred from multi-view synthesis rather than measured directly.")
    limits.extend(a.limit or [])

    def size(name):
        return f"{paths[name]['bytes'] / 1e6:.1f} MB"

    def counts(n):
        return f"{n:,}"

    def duration(x):
        n = round(x)
        return f"{n // 60:02}:{n % 60:02}"

    build_meta = dict(
        title=title,
        task=config["task"],
        models=models,
        labels=labels,
        source=config["source"],
        sh=config["sh"],
        orbit=orbit,
        compare=compare,
        poster=poster,
        chapters=sections,
        viewer=quote(viewer),
        notes=quote(a.notes),
    )
    plain = dict(
        TITLE=title,
        CAPTION=caption,
        VIEWER=quote(viewer),
        NOTES=quote(a.notes),
        PLY_SIZE=size("model.ply"),
        VIEWER_SIZE=size(viewer),
        ORBIT_TIME=duration(orbit["duration"]),
        COMPARE_TIME=duration(compare["duration"]),
        A_COUNT=counts(models[0]["count"]),
        B_COUNT=counts(models[1]["count"]),
        A_PREVIEW=counts(models[0]["packed_count"]),
        B_PREVIEW=counts(models[1]["packed_count"]),
        A_LABEL=labels[0],
        B_LABEL=labels[1],
        CH_COUNT=str(len(chapters)),
        ORBIT_SHAPE=f"{orbit['width']} / {orbit['height']}",
        COMPARE_SHAPE=f"{compare['width']} / {compare['height']}",
        SH=str(models[1]["degree"]),
        SHORT_HASH=models[1]["sha256"][:12],
        SHA=models[1]["sha256"],
    )
    parts = {k: escape(v) for k, v in plain.items()}
    parts.update(
        MASTERS="".join(f'<a href="{url}" target="_blank" rel="noopener">{escape(text)}</a>' for url, text in masters),
        DATA=json.dumps(build_meta, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c"),
        CSS=(HERE / "overview.css").read_text(encoding="utf-8"),
        JS=(HERE / "overview.js").read_text(encoding="utf-8"),
        LIMITS="\n".join("<li>" + escape(s) + "</li>" for s in limits),
    )
    src = (HERE / "overview.html").read_text(encoding="utf-8")
    built = re.sub(r"__([A-Z_]+)__", lambda match: parts[match[1]], src)
    with dest.open("x", encoding="utf-8") as f:
        f.write(built)
    data = dict(meta=build_meta, files=paths, output=dict(name=dest.name, sha256=digest(dest), bytes=dest.stat().st_size))
    if a.log:
        a.log.parent.mkdir(parents=True, exist_ok=True)
        with a.log.open("x", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(data["output"], ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError, IndexError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Overview build failed: {exc}")
