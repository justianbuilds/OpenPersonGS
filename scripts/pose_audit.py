#!/usr/bin/env python3
"""Read-only head-pose neutrality audit for V3 animation prep (468 3D face landmarks + 3x4 head transforms)."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np


def audit(landmarks, motion, tolerance=3.0, neutral=0):
    x = np.asarray(landmarks, dtype=float)
    if x.shape != (468, 3) or not np.isfinite(x).all():
        raise ValueError("Expected finite 468x3 facial landmark coordinates in the same pose/scene")
    names = motion["bones"]
    if names.count("head") != 1:
        raise ValueError("Expected a single unique 'head' bone control")
    m = np.asarray(motion["frames"], dtype=float)
    if m.ndim != 4 or m.shape[1:] != (len(names), 3, 4) or not len(m) or not np.isfinite(m).all():
        raise ValueError("Expected non-empty finite world transforms of shape [T, bones, 3, 4]")
    rot = m[:, names.index("head"), :, :3]
    if not 0 <= neutral < len(m) or not 0 < tolerance < 90:
        raise ValueError("Neutral frame index or angle tolerance out of range")
    if np.max(abs(rot @ rot.transpose(0, 2, 1) - np.eye(3))) > 0.002 or np.min(np.linalg.det(rot)) <= 0:
        raise ValueError("Head transforms are not valid rigid rotations")
    pairs = [(33, 263), (133, 362), (127, 356), (234, 454)]
    axes = np.array([x[b] - x[a] for a, b in pairs])
    if np.min(np.linalg.norm(axes, axis=1)) < 1e-8:
        raise ValueError("Degenerate paired landmark distance")
    dirs = np.einsum("nij,kj->nki", rot, axes)
    valid = np.linalg.norm(dirs[:, :, :2], axis=2) > 0.48 * np.linalg.norm(axes, axis=1)
    usable = np.all(valid, axis=1) & (dirs[:, :, 0] > 0).all(1)
    if not usable[neutral]:
        raise ValueError("Selected neutral frame is in extreme profile or flipped; pick a clean frontal frame")
    angles = np.rad2deg(np.arctan2(dirs[:, :, 1], dirs[:, :, 0]))
    ang = angles[usable, 0]
    warnings = []
    if abs(angles[neutral, 0]) > tolerance or abs(np.median(angles[neutral])) > tolerance:
        warnings.append("Neutral pose still exhibits roll tilt; inspect skull/neck alignment rather than loop closure alone")
    if (ang > tolerance).all() or (ang < -tolerance).all():
        warnings.append("All usable frames tilt toward the same side beyond tolerance")
    return dict(
        status="review" if warnings else "pass",
        warnings=warnings,
        samples=len(m),
        valid_samples=int(usable.sum()),
        limit_deg=tolerance,
        neutral_frame=neutral,
        source_outer_eye_deg=float(np.degrees(np.arctan2(axes[0, 1], axes[0, 0]))),
        neutral_pairs_deg={f"{a}-{b}": round(float(v), 4) for (a, b), v in zip(pairs, angles[neutral])},
        outer_eye_range_deg=[float(min(ang)), float(max(ang))],
        median_abs_deg=float(np.median(abs(ang))),
        scope="Y-up, +Z front rigid skull estimate under orthographic projection; visually inspect rendered clips too.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("anchors", type=Path, help="NPZ containing unrectified 468x3 landmarks under key 'X'")
    parser.add_argument("motion", type=Path, help="JSON containing 'bones' and 'frames' [T, B, 3, 4]")
    parser.add_argument("--neutral", type=int, default=0)
    parser.add_argument("--tolerance", type=float, default=3.0)
    args = parser.parse_args()
    with np.load(args.anchors, allow_pickle=False) as data:
        result = audit(data["X"], json.loads(args.motion.read_text(encoding="utf-8")), args.tolerance, args.neutral)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["warnings"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
        print(f"Pose audit failed: {e}", file=sys.stderr)
        sys.exit(2)
