"""Does I-JEPA (ViT-H/14) give usable SeeSaw groups next to DINO v1 and DINOv2? Same K-means (K=8), same images.
Run: python experiments/world-model/compare_jepa.py   -> results/*.png, ijepa_comparison.json (needs: pip install transformers; HF_HUB_DISABLE_XET=1 if the download fails)"""
import json, pathlib, statistics as st, sys, time
import numpy as np, torch
from PIL import Image
from scipy.optimize import linear_sum_assignment
from sklearn.metrics import silhouette_score

HERE = pathlib.Path(__file__).resolve().parent
root = HERE.parents[1]
sys.path.insert(0, str(root / "sidecar"))
from models.base import IMAGENET_MEAN, IMAGENET_STD, channel_norm, to_input
from models.dino_v1 import DinoV1Encoder
from models.dinov2 import Dinov2Encoder
from processing.grouping import cluster_patches, upsample_nearest
from transformers import IJepaModel

dev = "cuda"
class IJepa:
    name, grid = "ijepa_vith14", 16
    def __init__(self):
        self.m = IJepaModel.from_pretrained("facebook/ijepa_vith14_1k", add_pooling_layer=False).eval().to(dev)
        self.params = sum(p.numel() for p in self.m.parameters()) / 1e6
    @torch.inference_mode()
    def feats(self, img):
        x = to_input(img, IMAGENET_MEAN, IMAGENET_STD, dev)
        t = self.m(pixel_values=x).last_hidden_state[0]          # (256, 1280), no CLS token
        t = channel_norm(t); t = torch.nn.functional.normalize(t, dim=-1)
        return t.float().cpu().numpy()
class Wrap:
    def __init__(self, enc, name, grid): self.e, self.name, self.grid = enc, name, grid
    def feats(self, img): return self.e.encode(img).features
    @property
    def params(self): return sum(p.numel() for p in self.e.model.parameters()) / 1e6

models = [Wrap(DinoV1Encoder(dev), "dino_v1_vits16", 14), Wrap(Dinov2Encoder(dev), "dinov2_vits14", 16), IJepa()]
imgs = {p.stem: np.array(Image.open(p).convert("RGB").resize((224, 224))) for p in sorted((root / "sidecar/fixtures/images").glob("*.png"))}
pal = np.array([[230,25,75],[60,180,75],[255,225,25],[0,130,200],[245,130,48],[145,30,180],[70,240,240],[240,50,230]], np.uint8)

def agree(a, b):  # best one-to-one match of group IDs, share of pixels that agree
    m = np.zeros((8, 8));  np.add.at(m, (a.ravel(), b.ravel()), 1)
    r, c = linear_sum_assignment(-m); return float(m[r, c].sum() / a.size)

res = {"models": {m.name: {"params_M": round(m.params, 1)} for m in models}, "images": {}}
for iname, img in imgs.items():
    maps, tiles = {}, [img]
    for m in models:
        f = m.feats(img); lab, _ = cluster_patches(f, 8)
        sil = float(silhouette_score(f, lab, metric="cosine"))
        pix = upsample_nearest(lab.reshape(m.grid, m.grid), 224); maps[m.name] = pix
        tiles.append(pal[pix]); res["models"][m.name].setdefault("silhouette", {})[iname] = round(sil, 3)
    names = list(maps)
    res["images"][iname] = {f"{a} vs {b}": round(agree(maps[a], maps[b]), 3) for i, a in enumerate(names) for b in names[i+1:]}
    Image.fromarray(np.concatenate(tiles, 1)).save(HERE / f"results/{iname}_groups.png")
for m in models:   # timing: encode + K-means, GPU, warm
    img = next(iter(imgs.values())); ts = []
    for i in range(25):
        t = time.perf_counter(); f = m.feats(img); torch.cuda.synchronize(); cluster_patches(f, 8); ts.append((time.perf_counter() - t) * 1000)
    res["models"][m.name]["encode_plus_kmeans_ms_median"] = round(st.median(ts[5:]), 1)
res["models"]["ijepa_vith14"]["note"] = "no CLS token, so SeeSaw's CLS-attention brightness does not exist for it"
(HERE / "results/ijepa_comparison.json").write_text(json.dumps(res, indent=2)); print(json.dumps(res, indent=2))
