#!/usr/bin/env python3
"""Build a self-contained single-file offline 3DGS WebGL viewer (supports A/B toggle & SH2 sheen toggle)."""
import argparse
import base64
import gzip
import html
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
if not (HERE / "gaussian_ply.py").is_file():
    sys.path.insert(0, str(HERE.parent / "scripts"))
from gaussian_ply import check_ply, digest as sha, open_ply


def require(ok, note):
    if not ok:
        raise ValueError(note)


def num(value, field):
    require(isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value), f"Camera field {field} must be finite")
    return value


def triple(value, field):
    require(isinstance(value, list) and len(value) == 3, f"{field} must be a 3D coordinate list")
    return [num(v, field) for v in value]


def series(value, field):
    require(isinstance(value, list) and value, f"{field} must be a non-empty numeric array")
    return [num(v, field) for v in value]


def shot(data, pivot, radius, label):
    center = triple(data["center"], label + ".center")
    span = num(data["span"], label + ".span")
    pitch = num(data.get("pitch", 0), label + ".pitch")
    require(0 < span and -90 < pitch < 90, f"{label} span or pitch out of range")
    require(math.dist(center, pivot) < radius, f"{label} target lies outside camera orbit radius")
    item = dict(center=center, span=span, pitch=pitch)
    if "aspect" in data:
        aspect = num(data["aspect"], label + ".aspect")
        require(aspect > 0, f"{label} aspect must be positive")
        item["aspect"] = aspect
    return item


def camera(data):
    radius = num(data["radius"], "radius")
    require(radius > 0, "radius must be positive")
    pivot = triple(data["pivot"], "pivot")
    spec = shot(data, pivot, radius, "camera")
    pitches = list(dict.fromkeys(series(data.get("pitches", [spec["pitch"]]), "pitches")))
    require(all(-90 < x < 90 for x in pitches), "All pitch angles must lie strictly within (-90, 90)")
    spec.update(front_yaw=num(data["front_yaw"], "front_yaw"), radius=radius, pivot=pivot, pitches=pitches, details=[])
    if "yaws" in data:
        spec["yaws"] = series(data["yaws"], "yaws")
    seen = {"front", "back", "__proto__", "constructor", "prototype"}
    for d in data.get("details", []):
        key = d["key"]
        require(isinstance(key, str) and key.strip() and key not in seen, "Each detail shot needs a unique non-empty key (front/back reserved)")
        seen.add(key)
        s = shot(d, pivot, radius, key)
        s["key"] = key
        s["yaws"] = series(d["yaws"], key + ".yaws")
        s["yaw"] = num(d.get("yaw", s["yaws"][0]), key + ".yaw")
        if "label" in d:
            require(isinstance(d["label"], str) and d["label"].strip(), "Empty detail shot label")
            s["label"] = d["label"].strip()
        if "replay_yaws" in d:
            s["replay_yaws"] = series(d["replay_yaws"], key + ".replay_yaws")
        if "replay_seconds" in d:
            s["replay_seconds"] = num(d["replay_seconds"], key + ".replay_seconds")
            require(s["replay_seconds"] > 0, "replay_seconds must be positive")
        spec["details"].append(s)
    return spec


def metadata(path):
    require(path.suffix.lower() == ".ply", "Expected standard .ply Gaussian Splat file")
    info = check_ply(path, 1e-4)
    return dict(file=path.name, count=info["count"], degree=info["degree"], sha256=sha(path))


def for_viewer(path, degree, tmp, index):
    # Pad or truncate SH coefficients per channel in a temporary copy without touching source masters.
    src, fields, old = open_ply(path)
    old_n, new_n = (old + 1) ** 2 - 1, (degree + 1) ** 2 - 1
    labels = list("xyz") + [f"f_dc_{i}" for i in range(3)]
    labels += [f"f_rest_{i}" for i in range(new_n * 3)] + ["opacity"]
    labels += [f"{k}_{i}" for k, n in (("scale", 3), ("rot", 4)) for i in range(n)]
    mapped = []
    for name in labels:
        if name.startswith("f_rest_"):
            chan, slot = divmod(int(name[7:]), new_n)
            name = f"f_rest_{chan * old_n + slot}" if slot < old_n else None
        mapped.append(fields.index(name) if name else None)
    keep = [i for i, col in enumerate(mapped) if col is not None]
    take = [mapped[i] for i in keep]
    out = Path(tmp) / f"preview-{index}.ply"
    with out.open("xb") as f:
        header = ["ply", "format binary_little_endian 1.0", f"element vertex {len(src)}"]
        header += ["property float " + k for k in labels] + ["end_header", ""]
        f.write("\n".join(header).encode("ascii"))
        for i in range(0, len(src), 16384):
            piece = src[i:i + 16384]
            block = np.zeros((len(piece), len(labels)), dtype="<f4")
            block[:, keep] = piece[:, take]
            block.tofile(f)
    return out


def entry():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="Single model PLY, or baseline A for dual A/B comparison")
    parser.add_argument("output", type=Path, help="Output standalone HTML path (refuses overwrite)")
    parser.add_argument("--second", type=Path, help="Refined candidate B PLY in the same coordinate frame")
    parser.add_argument("--subject", type=Path, default=HERE.parent / "subject.json", help="Project subject.json")
    parser.add_argument("--reference", type=Path, help="Input photo (defaults to project source/original.*)")
    parser.add_argument("--title", default="3DGS Portrait", help="Viewer title")
    parser.add_argument("--label-a", default="V1 Baseline")
    parser.add_argument("--label-b", default="V2 Refined")
    parser.add_argument("--bg", default="#302d31")
    parser.add_argument("--sh", type=int, choices=(0, 1, 2), help="Explicit max SH degree for WebGL preview")
    parser.add_argument("--compression", type=int, choices=(0, 1, 2), default=2)
    parser.add_argument("--min-alpha", type=int, default=1)
    parser.add_argument("--log", type=Path, help="Write build verification manifest JSON to a fresh path")
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    require(output.suffix.lower() in (".html", ".htm"), "Output must be an HTML file")
    require(not output.exists(), "Output HTML already exists; choose a fresh filename")
    if args.log:
        require(not args.log.exists() and args.log.resolve() != output, "Log path already exists or collides with output")
    require(re.fullmatch(r"#[A-Fa-f0-9]{6}", args.bg), "Background must be #RRGGBB")
    require(1 <= args.min_alpha <= 254, "min-alpha must be between 1 and 254")
    project = args.subject.expanduser().resolve().parent
    data = json.loads(args.subject.expanduser().read_text(encoding="utf-8"))
    require(data.get("camera"), "Calibrate camera fields in subject.json first")
    spec = camera(data["camera"])
    if args.reference:
        image = args.reference.expanduser().resolve()
    else:
        files = [p for p in (project / "source").glob("original.*") if p.is_file()]
        require(len(files) == 1, "Pass --reference explicitly to specify the input photo")
        image = files[0]
    require(data.get("source_sha256") and sha(image) == data["source_sha256"], "Reference image SHA-256 differs from subject.json")
    raw = image.read_bytes()
    with Image.open(image) as im:
        wh = im.size
        mime = Image.MIME.get(im.format)
        require(mime in ("image/png", "image/jpeg", "image/webp", "image/avif"), "Reference must be a static web image")
        require(getattr(im, "n_frames", 1) == 1, "Reference must be a single static frame")
        im.verify()
    paths = [p.expanduser().resolve() for p in (args.model, args.second) if p]
    entries = [metadata(p) for p in paths]
    require(len(entries) == 1 or entries[0]["sha256"] != entries[1]["sha256"], "Both PLYs are identical; build single-model viewer")
    if args.sh is None:
        require(all(e["degree"] <= 2 for e in entries), "Viewer supports up to SH2; pass --sh 2 to explicitly downsample SH3")
        sh = max(e["degree"] for e in entries)
    else:
        sh = min(max(e["degree"] for e in entries), args.sh)
    versions = data.get("modules", {}).get("versions", {})
    for k, model in (("B_sha256", entries[-1]), ("A_sha256", entries[0] if args.second else None)):
        if versions.get(k):
            require(model and model["sha256"] == versions[k], f"PLY does not match subject.json {k}")
    info = dict(
        task=data.get("task"),
        scope=data.get("scope", "full"),
        source=dict(sha256=data["source_sha256"], size=list(wh), mime=mime),
        camera=spec,
        models=entries,
        compression=args.compression,
        minAlpha=args.min_alpha,
        bg=args.bg,
        sh=sh,
        encoding="gzip",
        title=args.title,
        labels=[args.label_a, args.label_b],
    )
    js = subprocess.check_output(
        [
            *(["node", str(HERE / "node_modules/esbuild/bin/esbuild")] if sys.platform == "win32" else [str(HERE / "node_modules/.bin/esbuild")]),
            "app.js", "--bundle", "--target=es2022", "--legal-comments=inline", "--minify",
        ],
        cwd=HERE,
    ).decode()
    lic = "\n".join(
        (HERE / "node_modules" / pkg / "LICENSE").read_text(encoding="utf-8")
        for pkg in ("three", "@mkkellogg/gaussian-splats-3d")
    )
    with tempfile.TemporaryDirectory() as tmp:
        blobs = []
        for i, p in enumerate(paths):
            packed = Path(tmp) / str(i)
            source = for_viewer(p, sh, tmp, i)
            with packed.open("wb") as dest:
                out = subprocess.run(
                    ["node", "--max-old-space-size=3750", "pack.mjs", source, str(sh), str(args.min_alpha), str(args.compression)],
                    cwd=HERE,
                    check=True,
                    stdout=dest,
                    stderr=subprocess.PIPE,
                )
            require(sha(p) == entries[i]["sha256"], "Source PLY changed during packaging")
            entries[i]["packed_sha256"] = sha(packed)
            entries[i]["packed_count"] = int(out.stderr.decode().strip().splitlines()[-1])
            payload = Path(tmp) / ("gz" + str(i))
            with packed.open("rb") as f, payload.open("wb") as z, gzip.GzipFile(fileobj=z, mode="wb", mtime=0, compresslevel=5) as gz:
                shutil.copyfileobj(f, gz, length=1 << 20)
            entries[i]["payload_bytes"] = payload.stat().st_size
            blobs.append(payload)
        parts = {
            "CSS": (HERE / "viewer.css").read_text(encoding="utf-8"),
            "JS": js.replace("</script", "<\\/script"),
            "TITLE": html.escape(args.title),
            "ORIGINAL": "data:" + mime + ";base64," + base64.b64encode(raw).decode(),
            "SIZE": f"{wh[0]} x {wh[1]}",
            "CONFIG": json.dumps(info, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c"),
            "LICENSE": html.escape(lic),
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        head, tail = (HERE / "template.html").read_text(encoding="utf-8").split("__BLOBS__")

        def insert(s):
            return re.sub(r"__([A-Z]+)__", lambda m: parts[m[1]], s).encode()

        # Stream base64 blobs to disk so two multi-hundred-MB payloads are never held decoded in RAM at once.
        with output.open("xb") as out:
            out.write(insert(head))
            for name, blob in zip(["model", "second"], blobs):
                out.write(f'<script id="{name}" type="application/octet-stream">'.encode())
                with blob.open("rb") as fp:
                    for block in iter(lambda: fp.read(3 * 2**18), b""):
                        out.write(base64.b64encode(block))
                out.write(b"</script>\n")
            out.write(insert(tail))
    report = dict(config=info, output=dict(name=output.name, bytes=output.stat().st_size, sha256=sha(output)))
    line = json.dumps(report, ensure_ascii=False, indent=2)
    print(line)
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        with args.log.open("x", encoding="utf-8") as f:
            f.write(line + "\n")


if __name__ == "__main__":
    try:
        entry()
    except subprocess.CalledProcessError as exc:
        if exc.stderr:
            print(exc.stderr.decode(errors="replace"), file=sys.stderr)
        raise
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        sys.exit(f"Viewer build failed: {exc}")
