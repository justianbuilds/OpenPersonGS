# 8-Stage Standard Operating Procedure

Every stage is recorded atomically on disk via `scripts/project.py`. On resume, always run `status` first and continue from the earliest unaccepted or invalidated stage.

## Starting & Resuming

```bash
# 1. Initialize an isolated project directory (copies source photo verbatim & locks SHA-256)
python3 scripts/project.py init /path/to/photo.png --scope auto

# 2. Freeze version-pinned QA & viewer tools into the project
python3 scripts/prepare.py "$PROJECT/tools-v01"
(cd "$PROJECT/tools-v01" && shasum -a 256 -c tools.sha256)

# 3. Inspect current stage, active job, or hash mismatches at any time
python3 scripts/project.py status "$PROJECT"
```

### State Transitions

| Situation | Command |
| :--- | :--- |
| Approve `input` after editing `subject.json` (`scope`, `visible`, `lock`) | `project.py pass "$P" input --note "Full-body standing figure locked" --evidence subject.json` |
| Register a GPU job before launching | `project.py start "$P" turn --job turn01 --note "RTX 3090 fixed-cam 124f"` |
| Close a completed sub-job without advancing stage | `project.py finish "$P" camera --job cam01 --exit-code 0 --note "Calibration ready" --evidence calibration/cameras.json` |
| Pass a stage with verified evidence | `project.py pass "$P" turn --job turn01 --exit-code 0 --note "Clean 360 turn" --evidence previews/turn01.jpg` |
| Pause on failure or decision gate | `project.py hold "$P" base --job base01 --exit-code 1 --note "Leg slicing detected" --evidence previews/base-legs.jpg` |
| Resume after resolving hold | `project.py resume "$P" base --note "Approved lower-body dewarp branch"` |
| Invalidate an earlier stage and everything downstream | `project.py rewind "$P" camera --note "Re-calibrating open-arc seam"` |

## Stage Gates in Detail

1. **`input` — Pixel Inspection & Anchor Locking**
   - Inspect raw pixels (EXIF orientation, real sharpness, margin around head/feet, background separation).
   - Fill `subject.json` with `scope` (`full`, `bust`, or `head`), `visible`, `inferred`, `lock`, and `risk_views`.
   - Record anatomical left/right and image left/right separately to prevent mirror bugs.
2. **`turn` — Fixed-Camera 360-Degree Self-Rotation**
   - Generate a stationary turntable video with fixed camera, fixed focal length, and silent duration audio (see `turnaround-and-base.md`).
   - Full-decode the video (`ffmpeg -xerror -f null -`) and inspect 5 cardinal angles plus hand-over-torso and ankle-crossover frames.
   - Reject any clip with walking steps, face swapping, camera zoom, or reverse rotation.
3. **`camera` — Alpha Matting, Open-Arc Calibration & Holdouts**
   - Extract full-frame RGBA mattes with preserved optical center (never crop each frame independently).
   - Run `scripts/camera_check.py <capture_dir> --neighbors <neighbors.json>`.
   - If the turnaround covers 342 deg rather than 360 deg, keep the real open-arc angles and mark the seam gap for slow 0.5-deg QA probing.
4. **`base` — Visual Hull & Geometry Gating**
   - Initialize 3D points via multi-view silhouette intersection and run base `gsplat` fitting.
   - Inspect horizontal + elevated + low-angle renders directly from the exported PLY.
   - **Hard gate:** Never attempt to cover sliced legs, floating soles, or doubled heels with multi-view inpainting. Fix non-rigid drift first.
5. **`views` — Geometry-Guided Multi-View Completion**
   - Render RGB + alpha (+ depth) geometry guides from the accepted base PLY across under-constrained elevations (e.g., +18 deg / -15 deg) and worst angles.
   - Register every generated view via scale/translation alignment + bidirectional optical flow (DIS or RAFT). Reject candidates that alter gaze, jaw, thumb orientation, or straps.
6. **`refine` — Guarded Zone-by-Zone Surgery**
   - Change **one attributable zone at a time** (hands, face/hairline, ponytail strands, skin micro-texture, thin straps, sandals, directional SH2 sheen).
   - Compare same-camera A/B renders on frontal, worst-case, adjacent, opposite-side, and held-out angles. Roll back any branch that boosts front PSNR while smearing oblique views.
7. **`sweep` — Full 1,080-View QA & Targeted Probes**
   - Run `scripts/sweep.py` in `quick` mode first, then `full` mode (`360 deg x 3 pitches = 1,080 views`) at delivery resolution with targeted `component` and `motion` probes.
   - Render representative full-resolution studio stills **before** encoding expensive 60fps videos.
8. **`release` — Offline Viewer & Cryptographic Proof**
   - Package the single-file WebGL viewer (`viewer/build.py`) and optional dual-version overview (`viewer/overview.py`), run Playwright offline verification (`viewer/verify.mjs`), and finalize with `scripts/check_release.py`.

## Preparing a Static Portrait for Animation (V3 Bridge)

Do not distort the user-approved static pose in `delivery/`. When branching into skeletal animation:
- Separate **identity** from **photo pose** on a dedicated branch; never treat a head tilt, raised shoulder, or asymmetric smile as the neutral rest frame.
- Validate head neutrality using `scripts/pose_audit.py <rig_input.npz> <motion.json> --neutral 0 --tolerance 3.0`.
- Lock camera and inspect close-up neck/chin/collarbone/strap seams on dark backgrounds before rendering long motion reels.
