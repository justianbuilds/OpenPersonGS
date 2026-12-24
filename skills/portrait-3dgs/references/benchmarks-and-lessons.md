# Real Benchmarks, Failed Branches & Honest Limitations

All numbers below come from an end-to-end single-GPU run on **one NVIDIA RTX 3090 (24 GB)** starting from a single `941 x 1672` synthetic portrait image.

## Quantitative Audit: Raw Base -> V1 (SH0) -> V2 (SH2)

| Metric | Raw Base | V1 Refined (`A`) | V2 Studio (`B`) | Notes |
| :--- | ---: | ---: | ---: | :--- |
| **Gaussian Splats** | 163,340 -> 122,951 (dewarped) | 841,557 | 1,632,489 – 1,648,606 | Studio V2 export uses SH2 (`~250 MB` raw PLY) |
| **Spherical Harmonics** | SH0 | SH0 | **SH2** | Directional satin sheen on garment; skin/geometry locked |
| **Ankle Lateral Drift (P90)** | 19.636 px | **5.229 px** | **5.229 px** | Fixed in Stage 04 lower-body dewarp |
| **Sole Vertical Drift (P90)** | 6.988 px | **2.188 px** | **2.188 px** | Eliminated horizontal leg slicing & doubled heels |
| **Aligned Front Face RGB MAE** (0–255) | — | 9.912 | **7.057 (-28.8%)** | Measured on 218x232 468-landmark feathered hull vs source |
| **Aligned Front Face PSNR** | — | 23.81 dB | **24.07 dB** | 3,284 eye/nose/mouth anchor pixels preserved |
| **Skin High-Freq Micro-Texture Std** | — | 0.44 (flat plastic) | **1.54** (source: 1.68) | Rejected over-sharpened candidates scored `2.08` & `2.37` |
| **Wrist Artifact Probe (392 views)** | — | 147 / 392 hits | **0 / 392 hits** | Dark-backdrop component probe reproducing exact V1 sliver |
| **Full 1,080-View QA Sweep Alerts** | — | — | **0 / 1,080** | `1080x1920`, pitches `0 / +18 / -15 deg`, alpha `> 117/255` |
| **12 Held-Out Neighbor Silhouette IoU** | — | 0.8881 | 0.8864 | -0.17 pp; minor trade-off from tighter wrist/strap cleanup |
| **12 Held-Out Neighbor Foreground PSNR** | — | 15.50 dB | 14.73 dB | Neighbor frames come from synthetic turnaround, not ground truth |

## What Failed (So You Don't Burn Compute Repeating It)

1. **Orbit LoRAs for turnaround generation:** Caused subtle focal-length breathing and background bleed that ruined silhouettes. Switching to fixed-camera self-rotation cut calibration median reprojection error down to **0.975 px**.
2. **Forcing 360-degree camera closure on a 342-degree turnaround:** Warped the lower legs and ankles. Keeping the real `342.03 deg` span and explicitly sweeping the `17.97 deg` gap at `0.5 deg` increments gave dramatically cleaner geometry.
3. **Full-image brightness/texture transfer onto skin:** Copied directional shadows and specular highlights around the entire 360-degree body, creating patchy bright spots on side angles (`std = 2.08–2.37`). Switching to surface-coordinate relative high-frequency transfer landed cleanly at `1.54`.
4. **Deleting the entire old upper-arm layer to fix a wrist halo:** Opened visible holes on the inner arm. Gradient-based per-splat visibility attribution isolated just **239** offending transition splats; shrinking their long axes inward eliminated `147/392 -> 0/392` hits without losing arm coverage.
5. **Over-optimizing front face MAE blindly:** One branch pushed frontal face MAE down to `6.201`, but introduced dark blotches across oblique cheeks. We rolled it back—never accept a frontal score gain that breaks side views.
6. **Encoding 60fps videos before inspecting full-resolution stills:** Our first full-body merge passed all 1,080 low-level pixel checks yet showed a pale underarm speck and a short back-strap gap at full resolution. Always inspect full-res representative stills before final video encoding.

## Honest Limitations

- **Static only (for now):** V2 is freely rotatable in 3D, not rigged or animated yet. Making single-photo 3DGS deform cleanly with a skeleton without tearing hair strands or thin straps is the active V3 frontier.
- **Single-photo inference:** Back of the ponytail, rear garment seams, occluded inner finger sides, and sandal soles are synthesized—not measured ground truth.
- **Baked directional lighting:** SH2 captures view-dependent satin sheen for the source studio light; it is not physically relightable under arbitrary new HDRIs.
- **Pose scope:** Verified cleanly across standing full-body portraits; seated poses, heavy multi-person occlusion, loose sheer gowns, and hand-held props require additional views or modified hulls.

## Research Inspirations

The local strand-curve representation and SH2 appearance passes draw inspiration from [HairGS](https://yimin-pan.github.io/hair-gs/), [Gaussian Haircut](https://eth-ait.github.io/GaussianHaircut/), and [GaussianShader](https://arxiv.org/abs/2311.17977), rendered via [gsplat](https://docs.gsplat.studio/) and displayed offline with [@mkkellogg/gaussian-splats-3d](https://github.com/mkkellogg/gaussian-splats-3d) and [Three.js](https://threejs.org/).
