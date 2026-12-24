---
name: portrait-3dgs
description: Reconstruct a high-detail, offline-rotatable static 3D Gaussian Splatting (3DGS) portrait from a single input photo on a single GPU. Supports staged visual checkpoints, crash-safe resumable runs, zone-by-zone surgical refinement (face, hairline, hands, thin straps, directional SH2 sheen), same-camera A/B verification, and standalone offline WebGL viewer packaging.
---

# Single-Photo 3DGS Portrait Workflow

Use this skill when given a single portrait photo and asked to build a high-detail, freely rotatable static 3D Gaussian Splatting model with visual verification and an offline interactive viewer.

> **Scope honesty:** A single photo contains zero ground-truth measurements of the back or self-occluded surfaces. Everything unseen is synthesized and explicitly documented as inferred. Static 3DGS is not a rigged mesh; keep pose/animation work on a separate branch (`V3`).

## Core Collaboration Rules

- **Preserve the input subject strictly:** Keep the exact identity, pose, proportions, expression, clothing, materials, and accessories from the source image. Determine scope (`full`, `bust`, or `head`) from the raw pixels first—never hallucinate missing lower bodies without explicit approval.
- **No global one-shot blind trust:** Show previews at every stage gate. If a stage passes visually, continue; if geometry breaks, halt and fix the root cause before spending multi-view refinement compute.
- **Freeze before refining:** Never overwrite an accepted `model.ply` or `delivery/` directory. Always freeze baseline `A` (PLY hash + camera snapshot + failure angles) before branching candidate `B`.
- **Use atomic state tracking:** Initialize new subjects with `scripts/project.py init <photo> --scope auto`. Resume existing runs via `scripts/project.py status <project_dir>`—never guess which PLY is latest by filename or timestamp.

## The 8 Stages

| Stage | Visual & Machine Evidence Required Before Passing | Gate Decision |
| :--- | :--- | :--- |
| `input` | Raw source pixels, SHA-256, scope (`full`/`bust`/`head`), visible vs inferred list, `subject.json` | Lock identity & clothing anchors |
| `turn` | Full decoded fixed-camera 360-deg self-rotation video + 5-angle contact sheet (front/right/back/left/return) | Reject identity drift, walking, zoom, or reverse turns |
| `camera` | RGBA foreground masks, `camera_check.py` JSON, calibrated angular span, max seam gap, holdout list, visual hull | Keep real open-arc seam gaps; never force a broken 360-deg closure |
| `base` | Re-rendered raw PLY orbit (0/+18/-15 deg) + close-ups of legs, shoes, hands, jaw | Fix non-rigid limb drift & slicing before any multi-view inpainting |
| `views` | Multi-view geometry guides, candidate images, optical-flow registration IoU/round-trip audit, curation manifest | Keep only geometrically aligned views; hold out un-inpainted views for QA |
| `refine` | Same-camera A/B videos & close-ups on prior failure frames + regression check on protected zones | Fix worst failure zone first while freezing protected geometry |
| `sweep` | `sweep.py --mode full` (1,080 views across 3 pitches) + targeted component & seam-gap motion probes + full-res stills | Zero pixel alerts still requires inspecting seams, under-hair, and straps |
| `release` | Verified `model.ply`, orbit videos, standalone offline WebGL viewer (`viewer/build.py`), `check_release.py` proof JSON | Deliver only after headless offline verification passes |

## Reference Playbooks

Read only the reference needed for your current stage:

1. **[workflow.md](references/workflow.md)** — End-to-end 8-stage standard operating procedure, state-machine commands (`project.py`), and neutral-pose rules when branching toward animation.
2. **[turnaround-and-base.md](references/turnaround-and-base.md)** — Fixed-camera single-image self-rotation (why Orbit LoRAs are avoided), open-arc camera calibration (`camera_check.py`), visual-hull initialization, and non-rigid lower-body dewarping.
3. **[zone-surgery.md](references/zone-surgery.md)** — Differentiable per-splat visibility attribution, multi-view registration thresholds, and modular refinement recipes for hands, face/hairline, ponytail strand curves, high-frequency skin texture, thin straps, and SH2 directional satin sheen.
4. **[qa-and-release.md](references/qa-and-release.md)** — 1,080-view multi-elevation gsplat QA sweeps (`sweep.py`), targeted component/motion probes, single-file offline WebGL viewer packaging (`viewer/build.py`), and cryptographic cross-verification (`check_release.py`).
5. **[benchmarks-and-lessons.md](references/benchmarks-and-lessons.md)** — Real RTX 3090 quantitative audit from V1 (841K SH0) to V2 (1.63M SH2), rejected approaches that failed in practice, and honest limitations.
