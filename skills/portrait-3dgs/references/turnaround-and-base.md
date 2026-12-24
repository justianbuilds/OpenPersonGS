# Turnaround Generation, Open-Arc Calibration & Base Geometry

## Why Fixed-Camera Self-Rotation Beats Orbit LoRAs

Early tests with camera-orbit LoRAs repeatedly suffered from three fatal geometric bugs for 3DGS reconstruction:
1. **Perspective & focal-length wobble:** Simulated camera orbits drift in radius and focal length mid-spin, inflating reprojection error past 4-6 px and doubling silhouettes.
2. **Background parallax confusion:** Rotating environments leak into foreground alpha mattes around hair strands and thin fabric straps.
3. **Pose/identity drift at 90-180 deg:** Orbit LoRAs prioritize cinematic camera motion over rigid-body preservation.

Switching to a **single-image fixed-camera self-rotation pass** (tested with MiniMax H3 Ref2VA on a single RTX 3090, `576x1024`, 24 fps, 124 frames, 20 steps, ~14m 32s wall time) locks the camera and studio lighting completely while rotating only the subject around one vertical axis.

### Silent Duration Driver + Prompt Template

Generate a clean 48 kHz mono silent WAV to pin clip length cleanly (example: 248,000 samples = ~5.17 s):

```bash
ffmpeg -v error -nostdin -n -f lavfi -i anullsrc=r=48000:cl=mono \
  -af atrim=end_sample=248000 -c:a pcm_s16le voice.wav
```

Use the structured template in [`configs/turnaround-prompt.txt`](../../../configs/turnaround-prompt.txt), filling `<Picture 1>` with exact clothing, visible framing, gaze, hairstyle, hand pose, and occlusion relationships. Always verify the full decoded stream before matting:

```bash
ffprobe -v error -show_entries stream=codec_name,width,height,nb_frames,avg_frame_rate,duration -of json video.mp4
ffmpeg -v error -nostdin -xerror -i video.mp4 -f null -
```

## Open-Arc Camera Calibration (Never Force Fake Closure)

Video generators frequently rotate ~340-350 deg even when returning visually near the front pose. Forcing the first and last frames onto 0 deg and 360 deg introduces shear across the entire torso and slices ankles apart.

1. **Extract full-frame RGBA mattes** keeping the exact image optical center and sequential frame indices (`0000`..`N-1`).
2. **Estimate rigid rotation axis & sign** from foreground feature tracks and bidirectional optical flow, then jointly optimize yaw, radius, pitch, scale, and principal point offset `(dx, dy)` where `f = H * scale * d`, `cx = W/2 + H * dx`, `cy = H * (0.5 + dy)` in a Y-up, `+Z` front coordinate frame.
3. **Audit before training** using `scripts/camera_check.py`:

```bash
python3 scripts/camera_check.py "$PROJECT/calibration/run01" --neighbors "$PROJECT/calibration/run01/neighbors.json"
```

- Exit `0`: numerical checks clean (still visually inspect worst frame & visual hull).
- Exit `1`: review flagged heuristics (e.g. `loop_ratio > 0.4`, reverse optical flow `> 6%`, open-arc `< 360 deg`, max angular gap `> min(30 deg, 1.85 * 360 / N)`, or working-res median reprojection error `> 2 px`).
- Exit `2`: invalid JSON, overlapping holdouts, duplicate/reversed yaw, or non-finite parameters.

> **Real benchmark (V2):** Keeping the real active interval (frames 2-121, 60 calibrated views) across `342.03 deg` achieved **0.975 px** median reprojection error (`1.678 px` worst view) while keeping the `17.97 deg` seam gap explicit for targeted 0.5-deg continuity QA.

## Visual Hull & Non-Rigid Lower-Body Dewarping

1. **Multi-view silhouette hull initialization:** Intersect foreground alpha silhouettes across calibrated cameras (example full-body grid: `52 x 96 x 52` spanning `2.05` height units around origin, 3 refinement levels) and assign initial splat colors by visibility and depth. Adjust bounding boxes for bust/head crops or wide garments.
2. **Inspect raw base PLY early:** Fit raw base (`~6,500-8,500` steps, `160K-180K` point cap) and inspect horizontal + oblique views.
3. **Fix non-rigid leg slicing before refinement:** Even rigid-looking turnarounds often have subtle ankle/sole sway across angles, creating horizontal "sliced bands" on calves and doubled sandal heels:
   - Track independent left/right leg axes (lateral drift) and ankle-strap / sole contact lines (vertical drift).
   - Down-weight occluded leg crossings, extreme thin side profiles, and truncated frames.
   - Apply smooth low-frequency bidirectional RAFT dewarping to the upper body, then run a guarded base refit with random backgrounds and constrained splat scale.
   - **Real benchmark:** Ankle lateral P90 drift dropped from **19.636 px to 5.229 px**; sole vertical drift dropped from **6.988 px to 2.188 px**; the corrected geometric base tightened from 163,340 noisy splats to a clean **122,951** hull with horizontal leg slicing eliminated.
