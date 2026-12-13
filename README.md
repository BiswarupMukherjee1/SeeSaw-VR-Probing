# See/Saw, and a test of JEPA ideas on top of it

This branch is a copy of the See/Saw VR project plus one experiment: **can a JEPA-style model be useful for See/Saw?** It does not change the app. The experiment lives in [`experiments/world-model/`](experiments/world-model/); the rest of the repository is the See/Saw implementation, described briefly at the end.

## The idea

See/Saw lets a user in VR look at a 3D scene and see how a Vision Transformer *groups* it. A capture of the current view goes to a Python service, a frozen DINO model turns it into patch features, K-means groups the patches into eight clusters, and the groups are painted back onto the scene.

JEPA (Joint-Embedding Predictive Architecture) is a family of models that learn by predicting in *feature space* instead of predicting pixels. That suggested two questions about See/Saw:

1. **Replace the encoder.** Would an I-JEPA encoder give groups as good as DINO's, so it could be a third model in the app?
2. **Predict the next view.** The groups always describe the view at the moment of the capture; by the time they arrive the head has moved. If a small network can predict the *next* view's patch features from the current features and the head movement, the groups could be predicted ahead, and a model that predicts features is exactly the JEPA recipe.

Both are feasibility checks on small data, not features of the app.

```mermaid
flowchart LR
    CAP["Capture of the view<br/>224 x 224"] --> ENC["Frozen encoder<br/>DINO or DINOv2"]
    ENC --> FEAT["Patch features"]
    FEAT --> KM["K-means<br/>8 groups"]
    KM --> PAINT["Groups painted<br/>on the scene"]
    Q1["Question 1<br/>swap the encoder for I-JEPA?"] -.-> ENC
    MOVE["Head movement"] --> WM["Question 2<br/>predict the next view's features"]
    FEAT --> WM
    WM -.-> KM
```


## Experiment A: I-JEPA as the encoder

**Method.** `compare_jepa.py` runs three encoders on the same two fixture images (`sidecar/fixtures/images/`) with exactly the same See/Saw grouping code (K-means, 8 groups):

| Encoder | Parameters | Features used |
| --- | --- | --- |
| DINO v1 ViT-S/16 (model A of the app) | 21.7 M | patch tokens, 14 x 14 grid |
| DINOv2 ViT-S/14 (model B of the app) | 22.1 M | patch tokens, 16 x 16 grid |
| I-JEPA ViT-H/14 (`facebook/ijepa_vith14_1k`) | 630.8 M | last-layer patch tokens (1280-dim), 16 x 16 grid |

It measures three things: how well separated the groups are (silhouette score of the K-means clusters, cosine distance), how much the group maps of two encoders agree (share of pixels in the same group after the best one-to-one matching of group numbers), and the time for encoding plus K-means on the GPU (median of 20 warm runs, NVIDIA RTX 4000 Ada, nearest-neighbour upsampling, no FeatUp).

```mermaid
flowchart LR
    IMG["Two fixture images"] --> A["DINO v1<br/>21.7 M parameters"]
    IMG --> B["DINOv2<br/>22.1 M parameters"]
    IMG --> C["I-JEPA ViT-H<br/>630.8 M parameters"]
    A --> KM["Same K-means<br/>8 groups"]
    B --> KM
    C --> KM
    KM --> M1["Group separation<br/>silhouette"]
    KM --> M2["Agreement between<br/>group maps"]
    KM --> M3["Time: encode<br/>plus K-means"]
```


**Results.**

| | DINO v1 | DINOv2 | I-JEPA ViT-H |
| --- | --- | --- | --- |
| Group separation, image 1 / image 2 | 0.32 / 0.24 | 0.32 / 0.35 | 0.20 / 0.21 |
| Encode + K-means (ms) | 12.7 | 15.4 | 67.8 |
| Has a CLS token (needed for See/Saw's attention brightness) | yes | yes | no |

| Group maps agree (image 1 / image 2) | |
| --- | --- |
| DINO v1 and DINOv2 | 57 % / 67 % |
| DINO v1 and I-JEPA | 37 % / 42 % |
| DINOv2 and I-JEPA | 38 % / 44 % |

**What it says.** The two DINO models already disagree on a third to two-fifths of the picture, and I-JEPA agrees with them clearly less (37 to 44 %). Its groups are less well separated, it is about 30 times larger and 4 to 5 times slower, and it has no CLS token, so See/Saw's attention channel would not exist. It is not a drop-in replacement. **What it does not say:** only two images and only the last layer were tried; a lower silhouette does not mean I-JEPA's features are poor, only that they cluster less cleanly into eight groups; and the silhouette scores come from feature spaces of different sizes (384 against 1280), so they compare roughly, not exactly.

## Experiment B: a small latent world model

**Question.** Given the DINOv2 patch features of the current view and the head movement, can a small network predict the features of the *next* view, and does that make the 8 groups better predicted?

**Data.** `gen_frames.gd` renders 600 short head-movement sequences in Godot with the real See/Saw rooms (test room, living room, street, saloon; 150 sequences each). A sequence is 5 frames of 224 x 224 pixels (field of view 70 degrees) and 4 random movements between them: turn left or right up to 12 degrees, tilt up to 4 degrees, move forward or back up to 0.15 m. Every movement is saved, so the action is known exactly. This gives 3000 frames.

```mermaid
flowchart LR
    G["Godot renders 600 sequences<br/>4 rooms x 150<br/>5 frames and 4 known movements each"] --> E["Frozen DINOv2<br/>16 x 16 patches x 384 values"]
    E --> F0["Features of frame t"]
    E --> F1["Real features of frame t+1"]
    MV["Movement<br/>turn, tilt, forward"] --> P
    F0 --> P["Predictor<br/>4-layer transformer, 3.5 M parameters"]
    P --> PRED["Predicted features of frame t+1"]
    PRED --> L["Loss: 1 minus cosine<br/>to the real features"]
    F1 --> L
    F0 --> BASE["Baselines without training<br/>copy and warp"]
    MV --> BASE
```


**Model.** Every frame is encoded once with the frozen DINOv2 encoder of the app (a 16 x 16 grid of 384-dimensional patch features). The predictor (`world_model.py`) is a small transformer: 4 layers, width 256, 8 heads, 3.5 M parameters. It sees the 256 patch features of the current view plus an embedding of the movement (yaw, pitch, forward) and outputs the next view's features as a correction added to the current ones. The loss is in feature space (1 minus cosine similarity to the real next features, JEPA style, no pixels). It trains for 80 epochs on 3600 frame pairs (AdamW, one-cycle learning rate, batch 64, fixed seed).

**Splits.** By sequence, never by frame. The street room is held out completely: the model never sees it in training. Validation is 20 % of the sequences of the other three rooms.

```mermaid
flowchart TB
    ALL["600 sequences"] --> SEEN["Test room, living room, saloon<br/>450 sequences"]
    ALL --> HELD["Street<br/>150 sequences, never trained on"]
    SEEN --> TR["Training<br/>360 sequences, 3600 pairs"]
    SEEN --> VA["Validation<br/>90 sequences, 360 pairs"]
    HELD --> TE["Unseen-room test<br/>600 pairs"]
```


**Baselines.** Both need no training:
- **copy**: predict that nothing changes.
- **warp**: shift the feature map sideways and up or down by the known head turn (the two signs are fixed on training data). It ignores forward motion.

A fourth method, **warp + correction**, uses the same network but adds its output to the *warped* features instead of the current ones, so the network only learns what the warp gets wrong.

```mermaid
flowchart LR
    F["Current features"] --> C["copy:<br/>use them as they are"]
    F --> W["warp:<br/>shift the map by the known head turn"]
    F --> N["learned predictor:<br/>add a learned change"]
    W --> WC["warp + correction:<br/>the network fixes what the warp gets wrong"]
```


**Metrics.** Mean patch cosine similarity to the real next features (all pairs), and See/Saw's own output: K-means with 8 groups on the real next features, predicted features assigned to those groups, and the share of patches given the same group as in the real next view ("group agreement"; computed on a subsample of the pairs, 90 to 180 per setting; the cosine uses all of them).

**Results.** Cosine / group agreement. Best per row in bold.

| Setting | copy | warp | learned | warp + correction |
| --- | --- | --- | --- | --- |
| Seen rooms, 1 step | 0.723 / 64 % | 0.825 / 77 % | **0.915 / 89 %** | 0.880 / 83 % |
| Seen rooms, 4 steps at once | 0.631 / 51 % | 0.764 / 69 % | **0.904 / 86 %** | 0.853 / 79 % |
| Seen rooms, small turns (under 10 degrees) | 0.744 / 67 % | 0.834 / 77 % | **0.916 / 88 %** | 0.884 / 84 % |
| Seen rooms, big turns (10 degrees or more) | 0.632 / 52 % | 0.788 / 72 % | **0.911 / 88 %** | 0.863 / 81 % |
| **Unseen room (street), 1 step** | 0.722 / 63 % | **0.830** / 74 % | 0.601 / 62 % | 0.800 / **77 %** |

Training the plain predictor took validation cosine from 0.48 (epoch 1) to 0.92 (epoch 80). One prediction takes 0.77 ms on the GPU (the predictor alone, without encoding the image).

**What it says.**
- In rooms it was trained on, the learned predictor is clearly best: 89 % group agreement against 77 % for the warp and 64 % for doing nothing, and it stays at 86 to 88 % for four steps ahead and for big turns, where copy and warp fall.
- In a room it has never seen, it is **worse than doing nothing** (cosine 0.60 against 0.72). The likely reason is that it memorised the layouts of the three training rooms: views from the same room overlap strongly between training and validation. This was not tested directly.
- The warp, with no learning at all, holds in every room. The head turn explains most of what can be predicted with this little data.
- The warp-plus-correction version keeps most of the warp's cosine in the new room (0.800 against 0.830) and gains 3 points of group agreement (77 % against 74 %). With one seed and one held-out room that gain is within noise, so it should not be counted as a win. In seen rooms it is worse than the plain predictor (83 % against 89 %).

**Limits.** One seed. Three training rooms, one held-out room. Rendered rooms with no moving objects. Head movement only (the warp ignores forward motion). Nothing here was run inside the app or the headset, and no gain in the app's latency or stability was measured. This is a feasibility check, not a working world model. The next steps that would matter are more rooms and seeds, a second held-out room, and real captures from the headset.

## Reproduce

```bash
cd godot && godot --headless --path . --import          # once
xvfb-run -a godot --path . --script "$PWD/../experiments/world-model/gen_frames.gd" -- ../build/world-model/frames 150 4
cd .. && pip install -r sidecar/requirements-ml.txt transformers
python experiments/world-model/world_model.py           # Experiment B, writes results/wm_results.json
python experiments/world-model/compare_jepa.py          # Experiment A, writes results/ijepa_comparison.json and the group images
```

The saved results are in [`experiments/world-model/results/`](experiments/world-model/results/). The scripts were run from a different folder layout than this one; from this layout only a syntax check was run, so the paths are the thing to watch on a first run. Training is not bit-for-bit repeatable (a rerun gave 62 % instead of 60 % on the unseen room).

---

## The See/Saw app this builds on

See/Saw is a Meta Quest 3S VR proof of concept for probing Vision Transformer attention in a 3D scene. A capture of the current view goes to a Python service that runs a frozen DINO v1 ViT-S/16 (model A) and, optionally, DINOv2 ViT-S/14 (model B), groups the patch features into eight clusters with K-means, sharpens them with FeatUp and returns the groups with their attention. The Godot client paints them back onto the scene and shows model B in a lens held in the hand. It reimplements *See/Saw: Embodied Probing of Vision Transformer Attention in Virtual Reality* (Xie and Lin, SIGGRAPH Posters 2026) for the Augmented and Virtual Reality course at the University of Bordeaux.

The full description of the app (pipeline, features, measured results, limitations, how to run it) is in the README of the [`implementation` branch](https://github.com/BiswarupMukherjee1/SeeSaw-VR-Probing/tree/implementation). Documentation of every component is in [docs/](docs/); the test record is [docs/testing.md](docs/testing.md).

## Credits and licenses

| What | Used for | Source | License |
| --- | --- | --- | --- |
| *See/Saw: Embodied Probing of Vision Transformer Attention in Virtual Reality*, Xie and Lin, SIGGRAPH Posters 2026 | The design this project reimplements | Paper | Cited, no code reused |
| DINO ViT-S/16 (Caron et al., 2021) | Model A, code and pretrained weights | [facebookresearch/dino](https://github.com/facebookresearch/dino), loaded with `torch.hub` at a pinned commit | Apache-2.0 |
| DINOv2 ViT-S/14 (Oquab et al., 2023) | Model B, code and pretrained weights | [facebookresearch/dinov2](https://github.com/facebookresearch/dinov2), loaded with `torch.hub` at a pinned commit | Apache-2.0 |
| FeatUp JBU upsamplers (Fu et al., ICLR 2024) | Pixel labels for both models; pretrained `dino16` and `dinov2` JBU checkpoints, SHA-256 pinned | [mhamilton723/FeatUp](https://github.com/mhamilton723/FeatUp) | MIT |
| CLIP (fork used by FeatUp) | Model B comparison script only | [mhamilton723/CLIP](https://github.com/mhamilton723/CLIP) | MIT |
| timm | Supervised ViT candidate in the model B comparison | [huggingface/pytorch-image-models](https://github.com/huggingface/pytorch-image-models) | Apache-2.0 |
| PyTorch, torchvision, scikit-learn, FastAPI and the other Python packages | Sidecar | [sidecar/requirements*.txt](sidecar) | Their own open-source licenses |
| Godot Engine 4.7.2 | Client | [godotengine.org](https://godotengine.org) | MIT |
| Godot OpenXR Vendors plugin | Quest build | [GodotVR/godot_openxr_vendors](https://github.com/GodotVR/godot_openxr_vendors), in `godot/addons/godotopenxrvendors/` | MIT; vendor loaders under Apache-2.0, and the Meta OpenXR SDK under its own license (`meta/LICENSE-SDK`) |
| 55 furniture and street props | Living room, street and saloon scenes | [Poly Haven](https://polyhaven.com/models), downloaded by `tools/fetch_props.py`; authors in [godot/assets/props/CREDITS.md](godot/assets/props/CREDITS.md) | CC0 1.0 |
| I-JEPA ViT-H/14 (Assran et al., 2023) | Encoder in Experiment A | Weights `facebook/ijepa_vith14_1k` from Hugging Face, loaded with `transformers`; check the model card's licence before reuse | See the model card |

