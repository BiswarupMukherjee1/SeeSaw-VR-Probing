# Experiment: a small latent world model for SeeSaw (11 Dec 2026)

Not part of the release. Question: given the current view's DINOv2 patch features and a head movement, can a small network predict the **next** view's features, and does that help SeeSaw's own output (the 8 groups)?

## What it does

1. `gen_frames.gd` renders 600 short head-movement sequences (4 rooms x 150 sequences x 4 steps, 224 x 224, camera FOV 70) with the real `DemoWorld` rooms and writes `meta.json` with every movement (dyaw deg, dpitch deg, forward m).
2. `world_model.py` encodes every frame once with the frozen model B of the app (`Dinov2Encoder`), then trains a 3.5 M-parameter transformer to predict the next features from the current features and the movement (loss in feature space, JEPA style). Splits are by sequence; the room `street` is held out completely.
3. Baselines: **copy** (nothing changes) and **warp** (shift the feature map by the known head turn, no learning; the two signs are calibrated on the training data).
4. Metrics: mean patch cosine, and the share of patches that fall in the same group as the real next frame (K-means K=8 on the real next features, predicted features assigned to those centroids).

`compare_jepa.py` is a separate check: I-JEPA ViT-H/14 against DINO v1 and DINOv2 on the two fixture images (same K-means, K=8).

## Results (`results/`)

| | copy | warp | learned | warp + correction |
| --- | --- | --- | --- | --- |
| Seen rooms, 1 step: cosine | 0.723 | 0.825 | **0.915** | 0.880 |
| Seen rooms, 1 step: group agreement | 64 % | 77 % | **89 %** | 83 % |
| Seen rooms, 4 steps at once: group agreement | 51 % | 69 % | **86 %** | 79 % |
| **Unseen room (street)**: cosine | 0.722 | **0.830** | 0.601 | 0.800 |
| **Unseen room (street)**: group agreement | 63 % | 74 % | 62 % | **77 %** |

The learned predictor is clearly best in rooms it was trained on and **worse than doing nothing in a room it has not seen**: the likely reason is that it memorised the layouts of the three training rooms (views of the same room overlap heavily between train and validation), but this was not tested, for example with a second held-out room. The warp needs no training and holds in every room. Adding a learned correction on top of the warp keeps most of the warp's cosine in the new room (0.800 against 0.830) and gains 3 points of group agreement, which is within what one seed and one held-out room can show. Single seed, three training rooms, synthetic rooms, head movement only: this is a feasibility check, not a world model.

I-JEPA (`results/ijepa_comparison.json`, `results/image*_groups.png`): 631 M parameters, 68 ms encode plus K-means against about 13 to 15 ms for the two DINO models, group separation (silhouette) 0.20 against 0.24 to 0.35, and no CLS token, so SeeSaw's attention brightness does not exist for it. Group maps agree only 37 to 44 % with the DINO models.

## Reproduce

```bash
cd godot && godot --headless --path . --import          # once
xvfb-run -a godot --path . --script "$PWD/../experiments/world-model/gen_frames.gd" -- ../build/world-model/frames 150 4
cd .. && pip install -r sidecar/requirements-ml.txt && python experiments/world-model/world_model.py
```

`build/` is ignored by git. The scripts were run from a different folder layout; only a syntax check was run from this location.
