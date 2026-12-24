#!/usr/bin/env python3
"""Multi-elevation 3DGS PLY re-rendering and QA sweep (Y-up, SH0-SH3, gsplat + CUDA)."""
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
from gaussian_ply import check_ply, digest, open_ply, require


def read_model(path, device="cuda"):
    import torch
    info = check_ply(path, 0.01)
    data, fields, degree = open_ply(path)

    def columns(names):
        mat = np.ascontiguousarray(data[:, [fields.index(n) for n in names]])
        return torch.as_tensor(mat, device=device)

    def group(name, count):
        return columns([f"{name}_{j}" for j in range(count)])

    dc = group("f_dc", 3)
    if degree:
        # Standard PLY stores f_rest channel-major; gsplat expects coefficient-major [N, K, 3].
        k = (degree + 1) ** 2 - 1
        rest = group("f_rest", 3 * k).reshape(-1, 3, k).transpose(1, 2)
        colors = torch.cat((dc[:, None, :], rest), dim=1)
    else:
        colors = dc * 0.28209479177387814 + 0.5
    scales = group("scale", 3).exp()
    require(scales.isfinite().all() and (scales > 0).all(), "Log-scales overflowed or underflowed after exp()")
    args = (columns("xyz"), group("rot", 4), scales, columns(["opacity"])[:, 0].sigmoid(), colors)
    return args, dict(name=path.name, points=info["count"], degree=degree, sha256=digest(path))


def camera(spec, yaw, pitch, center, span, width, height, anchor=None, window=None):
    a, b = np.radians([yaw + spec["front_yaw"], pitch])
    radius = float(spec["radius"])
    pivot = np.array(spec["pivot"], dtype=float)
    back = np.array([np.sin(a) * np.cos(b), np.sin(b), np.cos(a) * np.cos(b)])
    right = np.array([np.cos(a), 0.0, -np.sin(a)])
    v = np.eye(4)
    v[:3, :3] = np.stack([right, np.cross(right, back), -back])
    v[:3, 3] = -v[:3, :3] @ (pivot + radius * back)

    def normalized(pt):
        p = v[:3, :3] @ np.asarray(pt) + v[:3, 3]
        require(p[2] > 0, "Target point lies behind camera")
        return p[:2] / p[2]

    f = height * radius / span
    principal = np.array([width / 2, height / 2]) - normalized(center) * f
    if anchor is not None:
        # Crop an integer pixel window at delivery resolution while preserving exact subpixel alignment.
        pixel = principal + normalized(anchor) * f
        require(0 <= pixel[0] < width and 0 <= pixel[1] < height, "Probe anchor projects outside frame")
        origin = np.rint(pixel - np.asarray(window) / 2)
        require((origin >= 0).all() and (origin + window <= [width, height]).all(), "Probe window exceeds frame bounds")
        principal -= origin
    k = np.array([[f, 0, principal[0]], [0, f, principal[1]], [0, 0, 1.0]])
    require(np.isfinite([*k.ravel(), *v.ravel()]).all(), "Camera matrices contain non-finite entries")
    return v, k


def draw(scene, spec, yaw, pitch, shot, size, bg, ss=1, probe=None):
    import torch
    from gsplat import rasterization
    args, model = scene
    w, h = size
    if probe:
        v, k = camera(spec, yaw, pitch, shot["center"], shot["span"], w, h, probe["anchor"], probe["window"])
        w, h = probe["window"]
    else:
        v, k = camera(spec, yaw, pitch, shot["center"], shot["span"], w * ss, h * ss)
    v, k = [torch.as_tensor(m[None], dtype=torch.float32, device="cuda") for m in (v, k)]
    rgb, alpha, _ = rasterization(
        *args, v, k, w * ss, h * ss,
        packed=False,
        sh_degree=model["degree"] or None,
        near_plane=0.005 * spec["radius"],
        far_plane=4.0 * spec["radius"],
    )
    pix = torch.cat([rgb[0] * 255 + (1 - alpha[0]) * bg, alpha[0] * 255], 2)
    if ss > 1:
        pix = pix.reshape(h, ss, w, ss, 4).mean((1, 3))
    return pix.round().clamp(0, 255).byte().cpu().numpy()


def inspect(image, threshold):
    import cv2
    mask = (image[:, :, 3] > threshold).astype("uint8")
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return {"empty": True}
    main = 1 + int(stats[1:, 4].argmax())
    x, y, w, h, area = map(int, stats[main])
    envelope = cv2.dilate((lab == main).astype("uint8"), np.ones((7, 7), "uint8"))
    isolated = int((mask > envelope).sum())
    edge = int(mask[0].sum() + mask[-1].sum() + mask[1:-1, 0].sum() + mask[1:-1, -1].sum())
    return {
        "margin": [x, y, mask.shape[1] - x - w, mask.shape[0] - y - h],
        "area": area,
        "isolated_px": isolated,
        "border_px": edge,
    }


def point(v):
    return isinstance(v, list) and len(v) == 3 and all(math.isfinite(n) for n in v)


def pitches(values):
    return (
        isinstance(values, list)
        and values
        and len(set(values)) == len(values)
        and all(-90 < x < 90 for x in values)
    )


def validate(spec):
    for key in ("radius", "front_yaw", "span"):
        require(math.isfinite(spec[key]) and (key == "front_yaw" or spec[key] > 0), f"Invalid camera parameter: {key}")
    require(pitches(spec["pitches"]), "Missing valid unique pitch angles")
    require(point(spec["pivot"]) and point(spec["center"]), "Specify valid 3D coordinates for pivot and center")
    for shot in spec.get("details", []):
        require(
            point(shot["center"])
            and 0 < shot["span"] < math.inf
            and -90 < shot["pitch"] < 90
            and shot["yaws"]
            and all(math.isfinite(x) for x in shot["yaws"]),
            "Uncalibrated detail camera entry",
        )


def parse_probes(path, size, subject):
    if not path:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    require(
        data.get("source_sha256") and data["source_sha256"] == subject.get("source_sha256")
        and data.get("task") and data["task"] == subject.get("task"),
        "Probes config does not match subject task or source_sha256",
    )
    require(data["resolution"] == list(size), "Probe resolution does not match sweep resolution")
    seen, probes = set(), data["probes"]
    require(isinstance(probes, list) and probes, "Probe list is empty")
    for p in probes:
        require(p["key"] and p["key"] not in seen and pitches(p["pitches"]), "Invalid probe key or pitches")
        seen.add(p["key"])
        angles = []
        for start, stop, step in p["ranges"]:
            require(
                all(math.isfinite(x) for x in (start, stop, step))
                and step != 0
                and 0 <= (stop - start) / step <= 10000,
                "Invalid probe angular range or step",
            )
            n = round((stop - start) / step)
            require(abs(start + n * step - stop) < 1e-6, "Probe step does not align cleanly with end angle")
            angles.extend(start + j * step for j in range(n + 1))
        require(angles and len(set(angles)) == len(angles), "Probe angles empty or contain duplicates")
        p["yaws"] = angles
        require(len(p["window"]) == 2 and all(type(x) is int and x > 0 for x in p["window"]), "Invalid probe window size")
        if p["type"] == "component":
            require(
                point(p["anchor"])
                and p["channel"] in list("RGBA")
                and 0 <= p["threshold"] < 255
                and 0 < p["min_area"]
                and 0 <= p["radius_px"] < min(p["window"]) / 2
                and isinstance(p.get("expect_before_hit", False), bool),
                "Invalid component probe configuration",
            )
        elif p["type"] == "motion":
            require(
                len(p["ranges"]) == 1
                and len(angles) > 1
                and point(p["center"])
                and 0 < p["span"] < math.inf
                and p.get("ss", 1) in (1, 2, 3),
                "Invalid motion continuity probe configuration",
            )
        else:
            raise ValueError(f"Unknown probe type: {p['type']}")
    return probes


def components(frame, p):
    import cv2
    channel = frame[:, :, "RGBA".index(p["channel"])]
    h, w = channel.shape
    _, _, stats, _ = cv2.connectedComponentsWithStats(np.uint8(channel > p["threshold"]), connectivity=8)
    return [
        [x, y, a, b, k]
        for x, y, a, b, k in stats[1:].tolist()
        if x and y and x + a < w and y + b < h and k >= p["min_area"]
        and max(abs(x + (a - w) / 2), abs(y + (b - h) / 2)) <= p["radius_px"]
    ]


def test_probe(scene, spec, size, bg, p):
    hits, motion = [], []
    for pitch in p["pitches"]:
        last, diff = None, []
        for yaw in p["yaws"]:
            if p["type"] == "component":
                boxes = components(draw(scene, spec, yaw, pitch, spec, size, bg, probe=p), p)
                if boxes:
                    hits.append(dict(yaw=yaw, pitch=pitch, boxes=boxes))
            else:
                rgb = draw(scene, spec, yaw, pitch, p, p["window"], bg, p.get("ss", 1))[:, :, :3].astype("float32")
                if last is not None:
                    diff.append(float(np.abs(rgb - last).mean()))
                last = rgb
        if diff:
            k = int(np.argmax(diff))
            motion.append(
                dict(
                    pitch=pitch,
                    worst_pair=p["yaws"][k:k + 2],
                    mean=float(np.mean(diff)),
                    p95=float(np.percentile(diff, 95)),
                    max=max(diff),
                    diff=diff,
                )
            )
    return dict(
        sha256=scene[1]["sha256"],
        views=len(p["yaws"]) * len(p["pitches"]),
        hits=hits,
        motion=motion,
    )


def run(a):
    import torch
    import cv2
    from PIL import Image
    require(torch.cuda.device_count() == 1, "Pin CUDA_VISIBLE_DEVICES to a single dedicated GPU")
    require(not a.out.exists(), "Output directory already exists; choose a fresh directory")
    cv2.setNumThreads(2)
    config_hash = digest(a.config)
    src = json.loads(a.config.read_text(encoding="utf-8"))
    spec = src.get("camera", src)
    validate(spec)
    size = a.size or ([round(1920 * spec.get("aspect", 9 / 16)), 1920] if a.mode == "full" else [398, 714])
    require(min(*size, *a.detail_size) > 0 and min(a.background) >= 0 and max(a.background) <= 255, "Invalid size or background")
    probes = parse_probes(a.probes, size, src)
    if a.mode == "full":
        planned = {r["probe"] for r in src.get("risk_views", []) if isinstance(r, dict) and r.get("probe")}
        require(planned.issubset({p["key"] for p in probes}), "Full sweep is missing probes declared in subject.json risk_views")
    require(a.before or not any(p.get("expect_before_hit") for p in probes), "expect_before_hit requires --before baseline PLY")
    paths = ([a.before] if a.before else []) + [a.ply]
    scenes = [read_model(path) for path in paths]
    require(len({m["sha256"] for _, m in scenes}) == len(paths), "Baseline and candidate PLYs are identical; run single-model sweep")
    a.out.mkdir(parents=True, exist_ok=False)
    bg = torch.tensor(a.background, device="cuda", dtype=torch.float32)
    report = dict(
        camera=spec,
        mode=a.mode,
        resolution=size,
        detail_size=a.detail_size,
        detail_ss=a.detail_ss,
        task=src.get("task"),
        source_sha256=src.get("source_sha256"),
        config_sha256=config_hash,
        alpha_cutoff_byte=a.threshold,
        ignore_px=3,
        background=a.background,
        models=[m for _, m in scenes],
        orbits=[],
        details=[],
        probes=[],
    )
    grid, risky, margins = [], [], []
    for pitch in spec["pitches"]:
        strip, metrics = [], []
        for yaw in range(0, 360, 1 if a.mode == "full" else 45):
            frame = draw(scenes[-1], spec, yaw, pitch, spec, size, bg)
            stat = inspect(frame, a.threshold)
            if stat.get("empty") or stat["isolated_px"] or stat["border_px"]:
                risky.append([yaw, pitch])
            if "margin" in stat:
                margins.append(stat["margin"])
            metrics.append({"yaw": yaw, **stat})
            if yaw % 45 == 0:
                thumb = (max(1, round(size[0] * 357 / size[1])), 357)
                strip.append(cv2.resize(frame[:, :, :3], thumb, interpolation=cv2.INTER_AREA))
        grid.append(np.hstack(strip))
        report["orbits"].append({"pitch": pitch, "measurements": metrics})
        print(f"Completed pitch {pitch} deg ({len(metrics)} views)", file=sys.stderr, flush=True)
    Image.fromarray(np.vstack(grid)).save(a.out / "orbit.jpg", quality=94, subsampling=0)
    for i, shot in enumerate(spec.get("details", [])):
        for j in range(0, len(shot["yaws"]), 5):
            angles = shot["yaws"][j:j + 5]
            rows = [
                np.hstack([draw(m, spec, yaw, shot["pitch"], shot, a.detail_size, bg, a.detail_ss)[:, :, :3] for yaw in angles])
                for m in scenes
            ]
            name = f"detail-{i + 1:02}-{j // 5 + 1:02}.jpg"
            Image.fromarray(np.vstack(rows)).save(a.out / name, quality=95, subsampling=0)
            report["details"].append({"file": name, "key": shot.get("key", i + 1), "yaws": angles})
    extra, missed = 0, []
    for probe in probes:
        results = [test_probe(m, spec, size, bg, probe) for m in scenes]
        report["probes"].append(dict(config=probe, results=results))
        extra += len(results[-1]["hits"])
        if probe["type"] == "component":
            if probe.get("expect_before_hit") and not results[0]["hits"]:
                missed.append(probe["key"])
            note = f"hits={[len(r['hits']) for r in results]}"
        else:
            note = f"{results[-1]['views']} views (frame diff continuity diagnostic)"
        print(probe["key"], note, file=sys.stderr, flush=True)
    report.update(
        review_yaw_pitch=risky,
        min_margin=np.min(margins, axis=0).tolist() if margins else None,
        visual_review="Inspect full orbit, close-up details, occlusion transitions, and probe hits visually.",
    )
    report["before_not_reproduced"] = missed
    require(digest(a.config) == config_hash, "subject config changed during sweep; result invalidated")
    for path, meta in zip(paths, report["models"]):
        require(digest(path) == meta["sha256"], "PLY changed during sweep; result invalidated")
    (a.out / "sweep.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(
        json.dumps(
            {
                "views": sum(len(x["measurements"]) for x in report["orbits"]),
                "review": len(risky),
                "probe_hits": extra,
                "before_not_reproduced": missed,
                "details": len(report["details"]),
                "path": str(a.out),
            },
            ensure_ascii=False,
        )
    )
    return 1 if risky or extra or missed else 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ply", type=Path)
    p.add_argument("config", type=Path, help="Subject JSON or camera object (probes require full subject JSON)")
    p.add_argument("out", type=Path, help="Fresh output directory")
    p.add_argument("--mode", choices=["quick", "full"], default="quick")
    p.add_argument("--before", type=Path, help="Same-subject baseline PLY (rendered on top row of detail grids)")
    p.add_argument("--threshold", default=117, type=int, choices=range(1, 255), metavar="1..254")
    p.add_argument("--size", type=int, nargs=2, metavar=("W", "H"), help="Full-body W H (quick default 398x714, full default height 1920)")
    p.add_argument("--detail-size", type=int, nargs=2, default=[370, 450], metavar=("W", "H"))
    p.add_argument("--detail-ss", type=int, default=1, choices=(1, 2, 3), help="Supersampling factor for detail renders")
    p.add_argument("--background", type=int, nargs=3, default=[41, 39, 43], metavar=("R", "G", "B"))
    p.add_argument("--probes", type=Path, help="Targeted component/motion probe JSON for this subject")
    args = p.parse_args()
    import torch
    with torch.inference_mode():
        return run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError, OverflowError, IndexError) as exc:
        print(f"Sweep failed: {exc}", file=sys.stderr)
        sys.exit(2)
