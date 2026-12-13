# See/Saw: probing a Vision Transformer from inside a 3D scene

A Meta Quest 3S VR proof of concept that lets you *see how a Vision Transformer groups what you look at*. You aim at a view, press the trigger, and the scene is painted with the groups a frozen DINO model finds in that view, brighter where the model pays more attention. A second model can be compared on the same surfaces through a lens you hold in your hand.

It reimplements the idea of *See/Saw: Embodied Probing of Vision Transformer Attention in Virtual Reality* (Xie and Lin, SIGGRAPH Posters 2026) for the Augmented and Virtual Reality course at the University of Bordeaux. No code from the paper was used.

| Plain scene | After one probe (groups painted on the surfaces) |
| --- | --- |
| ![The saloon room without overlay](docs/evidence/b3/saloon_plain.png) | ![The saloon room painted with the eight groups](docs/evidence/b3/saloon_painted.png) |

## How it works

```mermaid
flowchart LR
    subgraph Q["Quest 3S: Godot client"]
        A["Trigger press"] --> B["Capture camera<br/>224 x 224 image, depth, pose"]
        H["Projection shader<br/>paints the groups on the surfaces"]
    end
    subgraph S["GPU machine: Python sidecar"]
        C["Model A: DINO v1<br/>Model B: DINOv2"] --> D["K-means: 8 groups<br/>and attention per group"]
        D --> E["FeatUp<br/>pixel labels"]
        E --> F["Match colors to<br/>the last applied probe"]
    end
    B -- "POST /probe" --> C
    F -- "label maps and attention" --> H
```

1. **Capture.** A dedicated 224 x 224 camera that follows the head takes the view when the trigger is pressed. The client keeps the camera pose, projection and a same-frame depth image with the capture.
2. **Probe.** The image goes to a small Python service (the sidecar) with `POST /probe`. It runs the requested models: **model A**, DINO v1 ViT-S/16, and **model B**, DINOv2 ViT-S/14. Both are frozen and used as they are.
3. **Group.** The patch features of each model are clustered with K-means into **eight groups**. The last-layer attention from the class token to each patch is averaged over the patches of each group.
4. **Sharpen.** The coarse patch grid (14 x 14 or 16 x 16) is upsampled to pixel labels with FeatUp, a learned upsampler, so group borders follow object edges.
5. **Keep colors steady.** The service matches the new groups to the client's last *applied* result, so a group keeps its color between nearby probes.
6. **Paint.** The client projects the labels back onto the scene geometry with a shader, using the saved depth so that surfaces hidden from the capture camera stay unpainted. Brightness shows attention, and the group under the controller ray is highlighted.

One probe over time:

```mermaid
sequenceDiagram
    participant U as User
    participant G as Godot client
    participant P as Sidecar
    U->>G: Trigger press
    G->>G: Capture view, depth and pose (readback, resize)
    G->>P: POST /probe (JPEG or PNG, models, match_against)
    P->>P: Models, K-means, FeatUp, color matching
    P-->>G: Label map and attention per model, server time
    G->>G: Project labels onto the saved view and depth
    G-->>P: Acknowledge, so the next probe matches against this result
    G-->>U: Painted surfaces, info card and timings
```

Groups are unsupervised clusters, not object classes: their numbers and colors can change when the view or the group count changes a lot. The request and response format is documented in [docs/api.md](docs/api.md).

## What you can do in the app

- **Two modes.** *Virtual room*: four rooms (a test room, a living room, a saloon, a street) built from 55 CC0 props. *Real world*: the Quest passthrough camera, with the groups shown on a window over the camera view. Painting the real room's surfaces is out of scope.
- **Comparison lens.** A disc held in the left hand shows model B's groups inside and model A's outside. It can be switched on and off, pinned in the world and resized. A *disagreement mode* shows model B only where it differs from A, with the agreement percentage.
- **Controls.** Right trigger probes, the right thumbstick walks, the right grip changes the number of groups, a help panel lists everything. On a desktop (no headset) the same controls are on the keyboard and mouse, see [docs/camera-probe.md](docs/camera-probe.md#every-time).
- **Timings.** An info card and a latency HUD show the time of each stage, the backend in use and whether the answer is real or from the mock server.

How the lens decides what to show:

```mermaid
flowchart TB
    R["One probe returns<br/>model A and model B label maps"] --> O["Outside the lens<br/>model A groups"]
    R --> I["Inside the lens<br/>model B groups"]
    R --> D["Disagreement mode<br/>model B only where it differs from A,<br/>with an agreement percentage"]
```

## Results so far

Measured on a Quest 3S with the sidecar on a GPU machine (NVIDIA RTX 4000 Ada), both models with FeatUp:

- 87 probes in a 6-minute session through the start menu, three rooms and the real-world mode: all answered by the real models, none failed.
- Server time about **41 ms** for model A and about **82 ms** for both models; FeatUp is the largest stage (25 to 30 ms per model), K-means about 2 ms.
- **0.25 to 0.6 s** from capture to result in that session, over an ssh tunnel; most of the difference to the server time is upload and network, not the GPU.
- Colors stay stable on a still view: in the saloon, 28 of 35 probes about half a second apart kept the same color order.

The session, its findings and the problems found are in [docs/evidence/headset-2026-12-11/quest-session-review.md](docs/evidence/headset-2026-12-11/quest-session-review.md); every test and its status is in [docs/testing.md](docs/testing.md).

## Limitations

- Groups are unsupervised and renumbered per probe (see above).
- One probe at a time: a trigger pressed while a probe runs is ignored.
- Real-world mode shows a flat result window in front of the camera view. It lines up only for things at about the window's distance.
- The headset frame rate during slow inference and head-motion-to-photon latency were not measured.
- The app needs a GPU machine for the real models and FeatUp; a mock mode answers with fixtures for development, and mock output is never evidence.

## Run it

1. **Backend** (GPU machine, Python 3.11): set up `sidecar/` as in [sidecar/README.md](sidecar/README.md), then `python server.py` from `sidecar/` (real models with FeatUp). For Godot work without the model stack, `python server.py --mock`.
2. **Desktop**: open `godot/project.godot` in Godot 4.7.2 and press Play. The start menu opens.
3. **Quest 3S**: one-time Android setup and deployment in [docs/camera-probe.md](docs/camera-probe.md#one-time-setup). Build and install with Godot's Remote Deploy, or export an APK to `build/seesaw-quest.apk` (not in git) and run `tools/quest.sh install`, which also connects the headset to the backend over USB. `tools/quest.sh pull-logs` copies the app's logs.
4. **Tests**: every suite and its command is in [docs/testing.md](docs/testing.md#running-every-test); the sidecar tests run with `cd sidecar && pytest -q`.

Engine: **Godot 4.7.2-stable**.

## Repository

| Path | Content |
| --- | --- |
| `godot/` | The Godot client: scenes, scripts (XR, network client, overlay, UI), the projection shader |
| `sidecar/` | The Python service: models, grouping, FeatUp, matching, mock mode, tests, comparison tools |
| `docs/` | API contract, per-component notes, test record and measurement evidence |
| `tools/` | Headset deployment script, prop downloader, end-to-end test runners |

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
