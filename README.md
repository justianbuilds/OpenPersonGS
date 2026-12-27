<div align="center">

# OpenPersonGS

**Open-source single-photo to 3D Gaussian Splatting (3DGS) human avatar & portrait pipeline for a single consumer GPU (RTX 3090 / 4090 / 5090).**

*Turn 1 photo into a 1.63M-splat, 60fps, offline-rotatable 3D human — zero multi-cam studio.*

<p>
  <strong>Built by Ian (<a href="https://x.com/justianbuilds">@justianbuilds</a>)</strong> ·
  Static v0.2.0 open-source here · Live V3 animated head &amp; hand builds drop first on <a href="https://x.com/justianbuilds"><strong>X (@justianbuilds) ↗</strong></a>
</p>

[![Follow @justianbuilds on X](https://img.shields.io/badge/X-@justianbuilds-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/justianbuilds)
[![Release](https://img.shields.io/badge/Release-v0.2.0-8B5CF6?style=for-the-badge)](https://github.com/justianbuilds/OpenPersonGS/releases)
[![Hardware](https://img.shields.io/badge/Verified_GPU-Single_RTX_3090_(24GB)-76B900?style=for-the-badge&logo=nvidia&logoColor=white)](configs/presets.json)
[![Splats](https://img.shields.io/badge/V2_Output-1.63M_SH2_Splats-2AB878?style=for-the-badge)](#quantitative-benchmarks-v1-vs-v2)
[![QA Sweep](https://img.shields.io/badge/QA_Sweep-1%2C080_Views_%C2%B7_0_Alerts-3B82F6?style=for-the-badge)](#3-run-the-1080-view-multi-elevation-qa-sweep)
[![Agent Skill](https://img.shields.io/badge/Agent_Skill-Codex_%7C_Claude_%7C_Antigravity-111827?style=for-the-badge)](skills/portrait-3dgs/SKILL.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)](LICENSE)

<br/>

<img src="assets/orbit-turntable.gif" alt="OpenPersonGS by @justianbuilds: single AI photo to 1.63M 3D Gaussian Splatting 360-degree human avatar turntable on a single RTX 3090" width="92%" />

<p><em>Left: single synthetic 2D input photo. Right: freely rotatable OpenPersonGS V2 3D Gaussian Splatting model (1,632,489 SH2 splats, 60fps studio turntable, single RTX 3090) — by <a href="https://x.com/justianbuilds">@justianbuilds</a>.</em></p>

</div>

---

> [!NOTE]
> **Live V3 motion builds & sharing credit:** Static `v0.2.0` is MIT open-source in this repo, while ongoing V3 animated head rotation, hand geometry tests, and new frontier model demos drop first on X at **[@justianbuilds](https://x.com/justianbuilds)**. If you test or feature `OpenPersonGS` on X, tagging **[@justianbuilds](https://x.com/justianbuilds)** helps me jump in directly on single-GPU setup questions.

## What Is OpenPersonGS?

**OpenPersonGS** is a practical, reproducible open-source workflow for building high-detail **3D Gaussian Splatting (3DGS) human portraits and avatars from a single image** on consumer GPUs (RTX 3090, 4090, 5090, and 16GB cards).

Single-photo 3D mesh fitting kept handing me a melted PS2 plastic doll. One-shot 3DGS wasn't much better: sliced calves, doubled heels, floating wrist slivers, melted side profiles, and flat plastic skin.

The breakthrough wasn't a magic prompt or a bigger model — it was **refusing to trust a single global pass**.

Instead, OpenPersonGS breaks single-image human reconstruction into an **8-stage render-and-inspect loop** where every stage gates the next with real pixel & SHA-256 checks, and each broken zone (legs, face/hairline, ponytail strands, hands, thin straps, wrist halos, satin sheen) gets surgical treatment while freezing everything that already looks right.

I burned through 100% of a weekly Codex quota running those visual inspection loops from `163K` shredded base splats to `841K` V1 and `1.63M` V2. This repo ships the **drop-in 8-stage agent skill**, **cryptographically locked QA & verification scripts**, **GPU VRAM presets**, and **standalone offline WebGL 3DGS viewer** so you don't have to burn a week hitting the exact same walls.

<p align="center">
  <img src="assets/hero-banner.jpg" alt="OpenPersonGS 4-stage evolution from single photo to 163K raw base, 841K V1, and 1.63M V2 Studio" width="100%" />
</p>

---

## Same-Camera Zone-by-Zone Surgery (V1 -> V2)

Every pair below is rendered from the **exact same camera extrinsics, focal length, and framing**. Top row: V1 (`841,557` SH0 splats). Bottom row: V2 (`1.63M` SH2 splats with directional satin sheen and surface-coordinate skin micro-texture).

<p align="center">
  <img src="assets/surgery-grid.jpg" alt="OpenPersonGS same-camera V1 vs V2 zone-by-zone close-up comparison" width="100%" />
</p>

### Why Geometry Gating Must Come Before Multi-View Refinement

Never try to cover non-rigid turnaround drift with multi-view inpainting — it only bakes double edges deeper into the cloud. In Stage 04 (`base`), tracking independent leg axes and ankle/sole contact lines cut lateral ankle drift from **19.64 px -> 5.23 px** and sole vertical drift from **6.99 px -> 2.19 px** before a single refinement view was ever added:

<p align="center">
  <img src="assets/leg-dewarp-proof.jpg" alt="Raw 163K sliced legs versus dewarped and refined OpenPersonGS V2 legs" width="100%" />
</p>

---

## The 8-Stage Pipeline

```mermaid
flowchart LR
    S1["01 Input<br/>Pixel audit &amp; SHA-256 lock"] --> S2["02 Turnaround<br/>Fixed-cam 360 self-rotation<br/>(no Orbit LoRA)"]
    S2 --> S3["03 Camera<br/>RGBA matte &amp; open-arc<br/>calibration (342 deg)"]
    S3 --> S4["04 Base Gate<br/>Visual hull &amp; non-rigid<br/>lower-body dewarp"]
    S4 --> S5["05 Multi-View<br/>Geometry guides &amp; optical<br/>flow curation"]
    S5 --> S6["06 Zone Surgery<br/>Grad attribution, hair,<br/>skin, straps &amp; SH2 sheen"]
    S6 --> S7["07 QA Sweep<br/>1,080 views (3 pitches)<br/>+ targeted probes"]
    S7 --> S8["08 Release<br/>Single-file offline WebGL<br/>viewer &amp; hash proof"]
```

### 4 Hard-Won Lessons That Actually Moved the Needle

1. **Ditch Orbit LoRAs for fixed-camera self-rotation.** Camera-orbit LoRAs breathe focal length mid-spin and bleed background parallax into hair/strap masks. Switching to a fixed-camera single-image self-rotation pass (tested on MiniMax H3 Ref2VA, `576x1024`, 124 frames, 20 steps, ~14.5 min on one RTX 3090) locked lighting and dropped calibration median reprojection error to **0.975 px**.
2. **Keep real open-arc seam gaps instead of forcing a fake 360-degree closure.** If a turnaround rotates `342.03 deg`, forcing frame `N` onto `360 deg` twists the ankles and shears the torso. Keep the true open-arc calibration (`scripts/camera_check.py`) and sweep the `17.97 deg` seam at `0.5 deg` increments during QA.
3. **Trace defects with differentiable per-splat visibility attribution.** Projecting 3D Gaussian centers onto a 2D artifact mask misses elongated ellipsoids crossing silhouettes. Replacing splat RGB with differentiable unit weights under the failing camera and backpropagating to each splat isolated **239** offending transition splats at the wrist cuff (`147/392 -> 0/392` hits) without deleting the upper-arm layer or punching holes.
4. **Separate skin tone from micro-texture, and freeze geometry before SH2.** Copying frontal lighting around 360 degrees produces patchy bright spots (`std 2.08-2.37`). Projecting relative high-frequency texture in surface coordinates landed at **`1.54`** (vs `1.68` source and `0.44` flat V1). Only after geometry is frozen do we fit SH2 directional residuals (`1,800` steps) so satin sheen shifts naturally without baking broken shapes.

---

## Quantitative Benchmarks (V1 vs V2)

All metrics measured on a single **NVIDIA RTX 3090 (24 GB)** starting from one `941 x 1672` synthetic photo. Trade-offs and rejected branches are reported alongside wins.

| Metric | Raw Base | V1 Refined (`A`) | V2 Studio (`B`) | Takeaway |
| :--- | ---: | ---: | ---: | :--- |
| **Splat Count** | 163,340 -> 122,951 | 841,557 | **1,632,489 – 1,648,606** | Clean dewarped hull before densifying |
| **Spherical Harmonics** | SH0 | SH0 | **SH2** | View-dependent satin sheen (`G` toggle in viewer) |
| **Ankle Lateral Drift (P90)** | 19.636 px | **5.229 px** | **5.229 px** | Eliminated horizontal calf slicing |
| **Sole Vertical Drift (P90)** | 6.988 px | **2.188 px** | **2.188 px** | Grounded sandals without doubled heels |
| **Aligned Front Face RGB MAE** (0–255) | — | 9.912 | **7.057 (-28.8%)** | Rejected a `6.201` branch that dirtied oblique cheeks |
| **Aligned Front Face PSNR** | — | 23.81 dB | **24.07 dB** | 3,284 eye/nose/mouth anchor pixels preserved |
| **Skin High-Freq Texture Std** | — | 0.44 (plastic) | **1.54** (source: 1.68) | Rejected noisy `2.08` & `2.37` candidates |
| **Wrist Artifact Probe (392 views)** | — | 147 / 392 hits | **0 / 392 hits** | Dark-backdrop component probe reproduces V1 defect |
| **Full 1,080-View QA Sweep Alerts** | — | — | **0 / 1,080** | `1080x1920`, pitches `0 / +18 / -15 deg` |
| **12 Held-Out Neighbor IoU** | — | 0.8881 | 0.8864 (-0.17 pp) | Honest trade-off from tighter wrist/strap pruning |

---

## GPU Presets (`configs/presets.json`)

Pre-tuned VRAM and splat budgets for consumer NVIDIA cards live in [`configs/presets.json`](configs/presets.json):

| Preset | VRAM | Turnaround Size | Target Splats | Max SH | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `rtx-3090-24gb` | 24 GB | `576 x 1024` (124f) | `1.65M` | SH2 | **Hardware-verified end-to-end** |
| `rtx-4090-24gb` | 24 GB | `576 x 1024` (124f) | `1.65M` | SH2 | Community-ready (PRs with wall times welcome!) |
| `rtx-5090-32gb` | 32 GB | `720 x 1280` (124f) | `2.00M` | SH2 | Community-ready (PRs with wall times welcome!) |
| `lighter-16gb` | 16 GB | `512 x 896` (96f) | `900K` | SH1 | Lighter cap for 4060 Ti 16GB / 4070 Ti S / 4080 |

---

## Quickstart

### Option A — Drop-In Agent Skill (Codex / Claude Code / Antigravity)

Copy the self-contained skill folder into your agent's skills directory so your coding agent automatically enforces all 8 stage gates, open-arc calibration checks, failure-zone surgery rules, and offline verification:

```bash
git clone https://github.com/justianbuilds/OpenPersonGS.git
cd OpenPersonGS

# For Codex
cp -r skills/portrait-3dgs "${CODEX_HOME:-$HOME/.codex}/skills/portrait-3dgs"

# Or project-local (.agents/skills/) for Antigravity / Claude Code / multi-agent setups
mkdir -p .agents/skills && cp -r skills/portrait-3dgs .agents/skills/portrait-3dgs
```

Then give your agent a single portrait photo and prompt:

> *"Use `$portrait-3dgs` on this photo. Keep the exact pose and outfit. Send a preview after every stage gate, continue when clean, and pause if geometry breaks."*

---

### Option B — Run the CLI Toolchain & Offline Viewer Directly

#### 1. Install Dependencies

```bash
# Core host tools (macOS / Linux)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# On your CUDA GPU machine (needed for sweep.py)
pip install torch gsplat opencv-python-headless scipy
```

#### 2. Initialize a Crash-Safe Project & Audit Calibration

Run these commands from the repository root. Replace `/path/to/photo.png` with your input photo and choose a fresh project directory.

```bash
# Register input photo with SHA-256 lock and isolated workspace
python3 scripts/project.py init /path/to/photo.png --scope auto --root projects/demo

# Freeze version-pinned QA + viewer scripts with tools.sha256
python3 scripts/prepare.py projects/demo/tools-v01
cd projects/demo
(cd tools-v01 && npm ci --no-audit --no-fund)
```

Run the remaining commands from `projects/demo`. After [turnaround and calibration](skills/portrait-3dgs/references/turnaround-and-base.md), audit the `poses.json` and `cameras.json` files in `calibration/run01`. Add `--neighbors calibration/run01/neighbors.json` to check a holdout list.

```bash
python3 tools-v01/camera_check.py calibration/run01
```

#### 3. Run the 1,080-View Multi-Elevation QA Sweep

After [refinement](skills/portrait-3dgs/references/zone-surgery.md), use your baseline and refined PLYs as `model_v1.ply` and `model_v2.ply`. Fill in the calibrated camera fields in `subject.json`.

Adapt [the example probes](configs/probes.example.json) to your subject in `probes.json`. Copy `task` and `source_sha256` from `subject.json` so the sweep can verify that the probes belong to this project.

```bash
# Quick 24-view sanity sweep
CUDA_VISIBLE_DEVICES=0 python3 tools-v01/sweep.py model_v2.ply subject.json out/quick --mode quick

# Full certified 1,080-view sweep (360 deg x 3 pitches) + A/B close-ups + targeted artifact probes
CUDA_VISIBLE_DEVICES=0 python3 tools-v01/sweep.py model_v2.ply subject.json out/sweep-v2 \
  --mode full --before model_v1.ply \
  --size 1080 1920 --detail-size 398 428 --detail-ss 2 \
  --background 43 40 42 --probes probes.json
```

#### 4. Package & Audit a Standalone Single-File Offline 3DGS Viewer

No server required — packs gzipped KSplat payloads, calibrated close-up cameras, and the original input photo into one double-clickable HTML file:

```bash
python3 tools-v01/build.py model_v1.ply delivery/viewer.html \
  --second model_v2.ply \
  --subject subject.json \
  --title "OpenPersonGS · V1 vs V2" \
  --label-a "V1 (841K)" --label-b "V2 (1.63M)" \
  --log logs/build.json

# Install the Chromium headless shell once for offline viewer verification
(cd tools-v01 && ./node_modules/.bin/playwright-core install chromium --only-shell)
node tools-v01/verify.mjs delivery/viewer.html logs/viewer-audit \
  --subject subject.json --build logs/build.json
```

For the release check, make sure `ffmpeg` and `ffprobe` are on your PATH and the rendered videos are in `delivery/`.

```bash
python3 tools-v01/check_release.py \
  --ply model_v2.ply --before model_v1.ply \
  --orbit delivery/orbit.mp4 --compare delivery/compare.mp4 \
  --viewer delivery/viewer.html --source source/original.* \
  --subject subject.json --sweep out/sweep-v2/sweep.json \
  --build logs/build.json --viewer-review logs/viewer-audit/verify.json \
  --probes probes.json --report logs/release.json
```

<details>
<summary><b>Interactive Keyboard Shortcuts in the Offline Viewer</b></summary>

Available shots depend on the camera presets in `subject.json`.

| Key | Action |
| :---: | :--- |
| `A` / `B` | Toggle baseline `A` and refined `B` at the exact same camera |
| `G` | Toggle directional SH2 sheen on/off |
| `I` / `?` | Open the input photo or keyboard help |
| `1` / `2` / `3` / `4` | Front / Half body / Face / Back |
| `7` / `8` / `9` / `H` / `C` | Profile / Hands / Shoes / Hair / Outfit |
| `0` | Swap anatomical left / right hand or foot |
| `←` / `→` | Step calibrated yaw angles for the active shot |
| `T` / `5` / `6` | Cycle pitch elevations / Highest pitch / Lowest pitch |
| `J` | Play / stop calibrated hand close-up sweep |
| `Space` / `P` / `R` / `F` | Auto-orbit / Point-cloud mode / Reset camera / Fullscreen |

</details>

---

## FAQ — Common Questions

### How does OpenPersonGS compare to one-click 3D mesh tools (Tripo, Meshy, etc.)?
If you need a fast rigged game mesh, one-click mesh generators win on speed every time. OpenPersonGS targets photorealistic **hair strands, thin fabric straps, micro-skin shading, and view-dependent satin sheen** that single-photo polygonal meshes usually flatten into plastic.

### Why not use a camera-orbit LoRA for the turnaround step?
Orbit LoRAs simulate camera motion with focal-length wobble and background parallax, which corrupts foreground alpha masks and doubles silhouettes during 3DGS fitting. Fixed-camera self-rotation keeps camera intrinsics and lighting locked (`0.975 px` median calibration error).

### Can OpenPersonGS animate like Apple's Vision Pro Persona or HUGS yet?
Not in `v0.2.0` — the current release produces a **static 360-degree rotatable 3DGS human**. Apple's Persona and HUGS rely on multi-pose video or depth capture to learn Gaussian deformation; bringing clean skeletal rigging and facial animation to single-photo 3DGS without tearing hair strands or thin straps is our active **V3** focus (and `scripts/pose_audit.py` is already included as the neutral-pose guard).

### What is included vs. what model weights do I bring?
OpenPersonGS ships the complete 8-stage agent skill, state machine, open-arc camera auditor, 1,080-view multi-elevation gsplat QA sweep + artifact probes, GPU VRAM presets, and standalone offline WebGL viewer. You bring your local turnaround generator (e.g. MiniMax H3 or equivalent fixed-camera video generator), foreground alpha matte model, and `gsplat` CUDA environment.

---

## Repository Structure

```text
OpenPersonGS/
├── skills/portrait-3dgs/           # Drop-in Agent Skill (SKILL.md + 5 deep engineering playbooks)
├── scripts/
│   ├── project.py                  # Atomic 8-stage state machine & SHA-256 evidence tracker
│   ├── prepare.py                  # Version-pinned tool freezer (tools.sha256)
│   ├── gaussian_ply.py             # Standard SH0–SH3 binary little-endian PLY parser & validator
│   ├── camera_check.py             # Open-arc angular coverage, reverse-flow & seam-gap auditor
│   ├── sweep.py                    # 1,080-view multi-elevation gsplat QA sweep + artifact/motion probes
│   ├── check_release.py            # End-to-end delivery verifier (PLY, FFmpeg decode, viewer blobs)
│   ├── release_proof.py            # Cryptographic cross-binding between sweep, build & browser audits
│   └── pose_audit.py               # 468-landmark neutral-pose head tilt auditor (V3 animation bridge)
├── viewer/                         # Complete single-file offline WebGL 3DGS viewer + A/B showcase + Playwright tests
├── configs/                        # RTX 3090 / 4090 / 5090 / 16GB presets, subject/probe schemas & H3 prompt template
└── assets/                         # README visual showcase figures & 360-degree turntable preview
```

---

## Honest Limitations & V3 Roadmap

- **Static 3DGS in v0.2.0:** Freely rotatable at 60fps, not rigged or animated yet.
- **Inferred unseen geometry:** Back of the hair, rear garment seams, inner finger surfaces, and occluded soles are synthesized from the turnaround pass — not directly measured.
- **Fixed studio lighting:** SH2 captures view-dependent sheen for the source lighting, not arbitrary HDRI relighting.

### V3 Roadmap — Making OpenPersonGS Move
- [x] Neutral-pose head-tilt isolation & 468-landmark audit (`scripts/pose_audit.py`)
- [ ] Clean neck, jaw, collarbone, and thin-strap binding under head rotation without tearing splats
- [ ] Independent facial expressions + hand gestures tested under locked-camera & orbiting 3D views
- [ ] Community GPU timing benchmarks on **RTX 4090** and **RTX 5090** (PRs & Issues welcome!)

Follow live V3 build logs on X: **[@justianbuilds](https://x.com/justianbuilds)**

---

## Author, Credits & License

Created and maintained by **Ian** ([@justianbuilds](https://x.com/justianbuilds) on X · [GitHub](https://github.com/justianbuilds)).

Built on top of the open-source 3DGS ecosystem:
- Rasterization: [gsplat](https://docs.gsplat.studio/)
- Offline WebGL Viewer: [@mkkellogg/gaussian-splats-3d](https://github.com/mkkellogg/GaussianSplats3D) & [Three.js](https://threejs.org/)
- Research inspiration for strand curves and directional appearance: [HairGS](https://yimin-pan.github.io/hair-gs/), [Gaussian Haircut](https://eth-ait.github.io/GaussianHaircut/), and [GaussianShader](https://arxiv.org/abs/2311.17977)

Released under the [MIT License](LICENSE).
