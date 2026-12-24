#!/usr/bin/env python3
"""Read-only validator for turnaround poses.json and cameras.json. Exit: 0=pass, 1=review, 2=fail."""
import argparse
import json
import math
from pathlib import Path
from statistics import median


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, label, minimum=None):
    require(type(value) in (int, float) and math.isfinite(value), f"{label} must be finite")
    require(minimum is None or value >= minimum, f"{label} is below {minimum}")
    return value


def integer(value, label, minimum=0):
    require(type(value) is int and value >= minimum, f"{label} must be an integer >= {minimum}")
    return value


def check_neighbors(path, selected, views, sign, k, gap, start, end):
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(rows, list) and rows, "Holdout neighbor list must be a non-empty JSON array")
    ids, distances, in_gap = set(), [], []
    for row in rows:
        f = integer(row["frame"], "neighbor frame")
        require(start <= f <= end and f not in ids, f"Neighbor frame {f} duplicated or outside active range")
        require(f not in selected, f"Neighbor frame {f} overlaps training camera selection; re-split holdouts")
        ids.add(f)
        a = number(row["yaw"], "neighbor yaw")
        pitch = number(row["pitch"], "neighbor pitch")
        require(-90 < pitch < 90, f"Neighbor frame {f} pitch out of bounds")
        da, v = min(
            ((abs((a - v["yaw"] + 180) % 360 - 180), v) for v in views),
            key=lambda pair: pair[0],
        )
        if 1e-6 < (a - views[k]["yaw"]) * sign % 360 < gap - 1e-6:
            in_gap.append(f)
        distances.append(
            dict(
                frame=f,
                nearest_frame=v["frame"],
                yaw_deg=round(da, 5),
                pitch_deg=round(abs(pitch - v["pitch"]), 5),
            )
        )
    return dict(
        count=len(ids),
        nearest=distances,
        inside_largest_gap=in_gap,
        max_nearest_yaw_deg=max(v["yaw_deg"] for v in distances),
        scope="Same-turnaround neighbor frames are internal diagnostics only; still inspect tracking and novel views.",
    )


def inspect(root, report, neighbors=None):
    poses, cameras = [
        json.loads((root / name).read_text(encoding="utf-8-sig"))
        for name in ("poses.json", "cameras.json")
    ]
    stats, views = cameras["stats"], cameras["views"]
    selected, degrees = poses["selected"], poses["selected_angles_deg"]
    warnings = poses["warnings"]
    require(isinstance(warnings, list) and all(isinstance(x, str) for x in warnings), "Invalid warnings format")
    report["source_warnings"] = warnings
    review = report["review_reasons"]
    frames = poses["frames"]
    require(all(isinstance(a, list) for a in (selected, degrees, frames, views)), "Frames and views must be arrays")
    n = integer(poses["frame_count"], "frame_count", 8)
    start = integer(poses["active_start"], "active_start")
    end = integer(poses["active_end"], "active_end")
    require(len(frames) == n and start + 6 <= end < n, "Invalid frame count or active interval")
    sign = integer(poses["camera_sign"], "camera_sign", -1)
    require(
        sign in (-1, 1) and sign == integer(stats["camera_sign"], "stats.camera_sign", -1),
        "camera_sign must be +1 or -1 and match across poses.json and cameras.json",
    )
    ratio = number(poses["loop_ratio"], "loop_ratio", 0)
    report["sequence"] = dict(
        frame_count=n,
        active_start=start,
        active_end=end,
        camera_sign=sign,
        loop_ratio=ratio,
        loop_mae=number(poses["loop_mae"], "loop_mae", 0),
    )
    for f in selected:
        integer(f, "selected frame")
    count = len(selected)
    report["selection"] = dict(count=count, unique=len(set(selected)), calibrated_views=len(views))
    require(count >= 3 and count == len(views) == len(degrees), "Insufficient views or mismatched list lengths")
    require(selected == sorted(set(selected)), "Selected frames contain duplicates or are unsorted")
    require(start <= selected[0] and selected[-1] < end, "Selected frames outside active interval or duplicate closure")
    report["selection"].update(first=selected[0], last=selected[-1])
    marks, motion, angles = set(selected), [], []
    for i, row in enumerate(frames):
        require(
            integer(row["index"], "frame index") == i and row["selected"] is (i in marks),
            f"Frame {i} index or selection flag mismatch",
        )
        if start <= i <= end:
            angles.append(number(row["angle_deg"], f"frame {i} angle_deg", 0))
            if i < end:
                motion.append(number(row["motion_to_next_px"], f"frame {i} motion_to_next_px"))
    require(all(b >= a for a, b in zip(angles, angles[1:])), "Active frame angles reversed")
    arc = angles[-1] - angles[0]
    require(0 < arc <= 360.001, "Estimated active angular arc out of range")
    report["sequence"].update(estimated_arc_deg=round(arc, 5))
    if abs(arc - 360) >= 0.001:
        review.append("Estimated arc is under 360 deg; keep real open-arc angles and inspect seam gap instead of stretching")
    speed = median(motion)
    require(speed > 0, "Median optical flow speed is non-positive")
    negative = sum(m < -0.12 * speed for m in motion) / len(motion)
    report["sequence"].update(reverse_motion_fraction=round(negative, 5))
    if ratio > 0.4 or negative > 0.06:
        review.append("High loop discrepancy or reverse optical flow; inspect for pauses, reverse turns, or limb motion")

    w = integer(stats["width"], "work width", 1)
    h = integer(stats["height"], "work height", 1)
    iw = integer(stats["image_width"], "image width", 1)
    ih = integer(stats["image_height"], "image height", 1)
    px = number(stats["median_px"], "stats.median_px", 0)
    yaw, errors = [], []
    for frame, angle, view in zip(selected, degrees, views):
        require(integer(view["frame"], "camera frame") == frame, f"Frame {frame} camera order mismatch")
        require(
            abs(number(angle, "selected_angles_deg") - angles[frame - start]) < 0.001,
            f"Frame {frame} angle mismatch",
        )
        for key in ("d", "scale", "pitch", "dx", "dy", "yaw"):
            number(view[key], f"frame {frame} {key}")
        require(view["d"] > 0 and view["scale"] > 0 and abs(view["pitch"]) < 90, f"Frame {frame} invalid intrinsics/pose")
        yaw.append(view["yaw"])
        errors.append(number(view["error_px"], f"frame {frame} error_px", 0))
    require(all(b > a for a, b in zip(degrees, degrees[1:])), "Selected pose angles duplicated or reversed")
    report["reprojection"] = dict(
        work_wh=[w, h],
        image_wh=[iw, ih],
        median_px=px,
        max_view_median_px=max(errors),
        worst_frame=selected[errors.index(max(errors))],
    )

    # Use calibrated yaw allowing +/-180 or 0 deg wrap; include closing seam gap from last back to first frame.
    steps = [((b - a) * sign + 180) % 360 - 180 for a, b in zip(yaw, yaw[1:])]
    require(min(steps) > 0, "Calibrated yaw has duplicates, reversal, or >=180 deg jump; check sign and frame order")
    span = sum(steps)
    require(span < 360 - 1e-6, "Calibrated yaw overlaps closure or exceeds one full revolution")
    gaps = steps + [360 - span]
    k = gaps.index(max(gaps))
    mid = (yaw[k] + sign * gaps[k] / 2 + 180) % 360 - 180
    lo, hi = mid - gaps[k] / 2, mid + gaps[k] / 2
    pad = median(steps)
    report["yaw_deg"] = dict(
        first=yaw[0],
        last=yaw[-1],
        directed_span=round(span, 5),
        min_step=round(min(steps), 5),
        median_step=round(median(steps), 5),
        closure_gap=round(gaps[-1], 5),
        max_gap=round(gaps[k], 5),
        gap_frames=[selected[k], selected[(k + 1) % count]],
        gap_absolute_interval=[round(lo, 5), round(hi, 5)],
        probe_absolute_range=[math.floor(lo - pad), math.ceil(hi + pad), 0.5],
    )
    if neighbors:
        report["neighbors"] = check_neighbors(neighbors, selected, views, sign, k, gaps[k], start, end)
        if not report["neighbors"]["inside_largest_gap"]:
            review.append("No holdout frame inside the largest yaw gap; add a slow 0.5-deg continuity sweep across the gap")
    if count < 24 or max(gaps) > min(30, 1.85 * 360 / count):
        review.append("Sparse views or large angular gap detected; inspect missing sector while keeping real non-uniform yaw")
    if px > 2 * max(w, h) / 576 or max(errors) > 4 * max(w, h) / 576:
        review.append("Elevated reprojection error at working resolution; inspect high-residual masks and rigidity")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Directory containing poses.json and cameras.json")
    parser.add_argument("--neighbors", type=Path, help="Holdout neighbor array JSON with frame, yaw, pitch entries")
    args = parser.parse_args()
    report = {
        "source_warnings": [],
        "review_reasons": [],
        "errors": [],
        "scope": "Gap interval uses calibrated absolute yaw; subtract front_yaw for local camera coordinates. Visual review still required.",
    }
    try:
        inspect(args.capture, report, args.neighbors)
    except (OSError, ValueError, TypeError, OverflowError, KeyError, IndexError) as exc:
        report["errors"].append(f"Missing field {exc}" if isinstance(exc, KeyError) else str(exc))
    code = 2 if report["errors"] else int(bool(report["source_warnings"] or report["review_reasons"]))
    report.update(
        status=["pass", "review", "fail"][code],
        exit_code=code,
        conclusion=["Numerical checks passed; visual inspection required", "Needs review", "Failed"][code],
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
