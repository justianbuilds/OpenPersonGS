# Zone-by-Zone Surgical Refinement

Global optimization washes out thin straps, fuses fingers, and drags front-view sharpness onto oblique angles as smudges. Once the base geometry gate passes, isolate and repair failure zones one module at a time while freezing protected regions.

## 1. Geometry-Guided Multi-View Completion & Flow Registration

1. Render uniform-size RGB + alpha (+ depth) guides from the accepted base PLY across under-constrained elevations (e.g. +18 deg and -15 deg) and worst angles.
2. Generate targeted detail references anchored strictly to the base guide silhouette and the original source photo. Always preserve exact pose, gaze, finger count, and garment layout.
3. **Register & filter every candidate before training:**
   - Perform rigid scale/translation alignment, then compute bidirectional optical flow (DIS or RAFT).
   - Measure pre/post IoU, width ratio, grayscale delta, reliable area fraction, median/P95 flow magnitude, and forward-backward round-trip error.
   - Starting sanity gates (scale proportionally with resolution): initial IoU `> 0.68`, aligned IoU `> 0.83`, mean gray diff `< 50`, reliable area `> 0.54`, width ratio `0.67-1.32`, median flow `< 16 px` at 1024px height.
   - **Reject candidates that pass IoU but change identity, gaze, jaw shape, thumb side, or buckle location.**
   - Tag every curated view explicitly as `qa_only`, `color_only`, `silhouette`, or `geometry`.

## 2. Differentiable Per-Splat Contribution Attribution

Projecting 3D Gaussian centers onto a 2D failure mask misses large anisotropic ellipsoids spanning across a boundary and falsely flags occluded splats behind the surface.

Instead, find the splats that **actually render into the defect pixels**:
1. Draw a tight mask around the artifact (e.g. a floating wrist sliver or jaw halo) plus a protection mask on adjacent clean skin/fabric.
2. Replace splat RGB with differentiable unit weights `w = ones(N)` under the exact failing camera, depth order, scales, and opacities.
3. Sum the rendered weighted output inside the artifact mask and backpropagate to `w` to get exact per-splat visible contribution `g_bad`. Repeat for the protection mask and neighboring views to get `g_keep`.
4. Target splats with high `g_bad` and low `g_keep`: visualize them highlighted first, then shrink long axes, pull slightly inward, attenuate opacity, or prune. Always re-render after merging to confirm no deeper ghost layer is exposed underneath.

## 3. Zone Recipes & Failure-Mode Playbook

| Failure Symptom | Root Cause to Check First | Targeted Fix |
| :--- | :--- | :--- |
| Floating skin sliver near wrist/hip | Old forearm transition splats + long-axis ellipsoids peeking past garment edge | Trace contributing splats via gradient attribution (e.g. 239 transition splats in V2); pull long axes inward and blend skin tone rather than deleting the entire upper-arm layer (which creates holes) |
| Blurry or plastic ponytail / curls | Insufficient directional anisotropy from sparse rear views | Extract hair/skin/cloth soft confidence maps, estimate 2D strand tangents via image-gradient structure tensors, trace curves on continuous depth surfaces, place elongated hair splats along curves, and multi-view vote to prune floating/eye-piercing strands (V2 voted 194,715 candidates down to 168,421 clean strands) |
| Flat plastic skin OR noisy sparkle | Direct full-image brightness transfer copies front shadows/glare around 360 deg | Separate low-frequency base tone from high-frequency micro-texture in surface coordinates; project relative high-frequency detail only where unoccluded. Measure std of `RGB_mean - GaussianBlur(sigma=1.75)` across skin patches (V2 target: `1.54` vs source `1.68` and flat V1 `0.44`) |
| Sharp front face, smudged oblique cheek | Single-view overfitting onto occluded areas | Freeze core eye/nose/mouth pixels (verified by 468-landmark hull), isolate outer cheek/jaw/neck band, fuse clean chin/neck boundary via multi-view alpha+depth TSDF where silhouette cracks occur |
| Floating thin straps or doubled bows | Thin structures lost in coarse hull or misaligned across rear views | Re-anchor straps between verified shoulder/neckline endpoints along the supporting torso surface; inspect with occluders hidden and visible |
| Fused fingers / mangled hands | Self-occlusion during turnaround | Multi-scale 21-keypoint detection + robust triangulation with anatomical bone-length constraints; optional localized hand-prior mesh fit (e.g. MakeHuman `hm08` hand/forearm) checked for zero non-adjacent triangle self-intersection before area-weighted surface splat sampling |
| Missing satin/fabric sheen across angles | SH0 constant color only | **Only after geometry is completely frozen:** fit SH2 directional residual terms (`~1,800` steps) on garment zones while keeping skin/geometry locked. Verify with the viewer's `G` toggle that highlights shift smoothly without moving shadows or baking broken geometry |

## 4. Regression Rule

Every time you merge a refined module:
1. Export the merged PLY and **reload it from disk** (never trust in-memory buffers alone).
2. Re-run the exact same-camera close-up renders for frontal, worst-side, oblique-back, and held-out angles.
3. Inspect full-resolution studio stills before committing to a full 60fps video encode.
