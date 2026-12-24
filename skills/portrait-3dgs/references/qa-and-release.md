# Multi-Elevation QA Sweep, Offline Viewer & Release Verification

## 1. Multi-Elevation gsplat QA Sweep (`scripts/sweep.py`)

Run directly from the exported binary little-endian PLY (Y-up, `+Z` front, SH0-SH3). Pin a single GPU via `CUDA_VISIBLE_DEVICES`.

```bash
# Fast sanity check (8 angles x 3 pitches = 24 views)
CUDA_VISIBLE_DEVICES=0 python3 scripts/sweep.py model_v2.ply subject.json out/quick-v01 --mode quick

# Full certified sweep (360 deg x 3 pitches = 1,080 views) + A/B close-ups + targeted probes
CUDA_VISIBLE_DEVICES=0 python3 scripts/sweep.py model_v2.ply subject.json out/sweep-v01 \
  --mode full --before model_v1.ply \
  --size 1080 1920 --detail-size 398 428 --detail-ss 2 \
  --background 43 40 42 --probes configs/probes.example.json
```

### What `sweep.py` Checks Automatically
- **Full-body silhouette safety (1,080 views):** Checks alpha `> 117/255` for empty frames, frame-edge clipping (`border_px`), minimum framing margins, and detached floating islands outside a 3px dilated main silhouette (`isolated_px`).
- **Component probes (`type: "component"`):** Projects a 3D anchor into exact delivery pixel space and crops an integer window around prior artifact zones (such as wrist cuffs). Setting `"expect_before_hit": true` verifies the detector actually reproduces the bug on baseline `A` before trusting a `0` hit count on candidate `B`.
- **Seam-gap continuity probes (`type: "motion"`):** Steps in `0.5 deg` increments across the calibrated open-arc gap at multiple pitches and logs mean/P95/max adjacent-frame RGB diffs.

## 2. Single-File Offline Interactive 3DGS Viewer (`viewer/build.py`)

Install pinned viewer dependencies once (purely local inside `viewer/`):

```bash
(cd viewer && npm ci --no-audit --no-fund)
```

Build a self-contained single-file HTML viewer (embeds gzipped quantized KSplat payloads + original photo + exact calibrated cameras):

```bash
# Dual-model A/B comparison viewer (press A/B to swap models at the exact same camera, G to toggle SH2 sheen)
python3 viewer/build.py model_v1.ply delivery/viewer.html \
  --second model_v2.ply \
  --subject subject.json \
  --reference source/original.png \
  --title "Single-Photo 3DGS · V1 vs V2" \
  --label-a "V1 (841K SH0)" \
  --label-b "V2 (1.63M SH2)" \
  --bg "#2b282a" \
  --log logs/build.json
```

For a single-model viewer, omit `--second`, `--label-a`, and `--label-b`.

### Interactive Shortcuts Built Into the Viewer
- `A` / `B` — Instant same-camera toggle between baseline A and refined B
- `G` — Toggle directional spherical harmonics (`SH2` sheen vs flat `SH0`)
- `I` — Open embedded source input photo overlay
- `1–9`, `H`, `C`, `0` — Jump to calibrated close-up presets & swap left/right anatomical sides
- `Left` / `Right` — Step calibrated yaw angles; `T` — cycle pitch elevations
- `J` — Replay smooth hand close-up sweep
- `Space` — Auto-orbit; `P` — point-cloud mode; `R` — reset camera; `F` — fullscreen

## 3. Automated Offline Headless Verification

Verify zero external network requests, zero console errors, 5 responsive viewports (`1440x900` down to `320x568`), touch pinch-zoom emulation, exact `B -> A -> B` pixel reproduction, and measurable `G` directional-sheen pixel delta:

```bash
node viewer/verify.mjs delivery/viewer.html logs/viewer-audit \
  --subject subject.json --build logs/build.json
```

If building the companion editorial showcase (`viewer/overview.py`), audit it too:

```bash
python3 viewer/overview.py delivery --build logs/build.json --subject subject.json --log logs/site.json
node viewer/verify-overview.mjs delivery/index.html logs/site-audit --build logs/site.json
```

## 4. Cryptographic Cross-Verification (`scripts/check_release.py`)

Tie every delivered artifact together—validates raw PLY finite values & unit quaternions, full-decodes every video stream with `ffmpeg -xerror`, verifies embedded source image bytes, decompresses embedded KSplat blobs from the viewer HTML to match build hashes, and validates sweep coverage and probe integrity:

```bash
python3 scripts/check_release.py \
  --ply delivery/model.ply --before model_v1.ply \
  --orbit delivery/orbit.mp4 --compare delivery/compare.mp4 \
  --viewer delivery/viewer.html --source source/original.png \
  --subject subject.json --sweep out/sweep-v01/sweep.json \
  --build logs/build.json --viewer-review logs/viewer-audit/verify.json \
  --probes probes.json --report logs/release.json
```
