"""Small latent world model for SeeSaw: predict the NEXT frame's DINOv2 patch features from the current ones
and the head movement (dyaw deg, dpitch deg, forward m). Encoder frozen. JEPA-style: loss in feature space.
Baselines: copy (nothing changes) and warp (shift the feature map by the known yaw/pitch, no learning).
Metrics: patch cosine, and SeeSaw's own output: do the predicted features give the same 8 groups as the real next frame?
Run: python experiments/world-model/world_model.py   (features/checkpoints cached in $SCRATCH, results in results/wm_results.json)"""
import json, os, pathlib, statistics as st, sys, time
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
root = HERE.parents[1]                                   # repository root
DATA = pathlib.Path(os.environ.get("WM_DATA", root / "build/world-model/frames"))   # gen_frames.gd output
SCRATCH = pathlib.Path(os.environ.get("SCRATCH", pathlib.Path(__import__("tempfile").gettempdir()) / "seesaw-wm")); SCRATCH.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root / "sidecar"))
dev = "cuda"; torch.manual_seed(0); np.random.seed(0)
meta = json.loads((DATA / "meta.json").read_text())
FOV, G = 70.0, 16                      # camera field of view (deg, Godot default = vertical, square image), patch grid

# ---------- 1. encode every frame once with frozen DINOv2 (model B of the app, same code path) ----------
fp = SCRATCH / "feats.npy"
if not fp.exists():
    from models.dinov2 import Dinov2Encoder
    enc = Dinov2Encoder(dev); out = []
    for s in meta:
        for name in s["frames"]:
            img = np.array(Image.open(DATA / name).convert("RGB"))
            out.append(enc.encode(img).features.astype(np.float16))
    np.save(fp, np.stack(out)); del enc
X = torch.from_numpy(np.load(fp)).float().view(len(meta), 5, G * G, 384)          # (seq, frame, patch, dim), L2-normalised
A = torch.tensor([s["actions"] for s in meta], dtype=torch.float32)               # (seq, 4, 3)
rooms = np.array([s["scene"] for s in meta]); print("rooms", {r: int((rooms == r).sum()) for r in set(rooms)})

# ---------- 2. splits: by sequence; and one whole room held out ----------
HELD = "street"; rng = np.random.RandomState(0)
seen = np.where(rooms != HELD)[0]; rng.shuffle(seen)
val_idx, train_idx, test_idx = seen[: len(seen) // 5], seen[len(seen) // 5:], np.where(rooms == HELD)[0]
def pairs(idx, one_step=False):
    ii, jj, aa, kk = [], [], [], []
    for i in idx:
        for t in range(4):
            for k in ([t + 1] if one_step else range(t + 1, 5)):
                ii.append(i); jj.append((t, k)); aa.append(A[i, t:k].sum(0))
    t0 = torch.tensor([j[0] for j in jj]); t1 = torch.tensor([j[1] for j in jj]); ii = torch.tensor(ii)
    return X[ii, t0], torch.stack(aa), X[ii, t1], (t1 - t0)
tr = pairs(train_idx); va = pairs(val_idx, True); te = pairs(test_idx, True)
va_multi = pairs(val_idx); print("pairs train/val/test:", len(tr[0]), len(va[0]), len(te[0]))

# ---------- 3. models ----------
class Predictor(nn.Module):
    def __init__(s, d=256, L=4):
        super().__init__()
        s.inp = nn.Linear(384, d); s.pos = nn.Parameter(torch.randn(1, G * G, d) * .02)
        s.act = nn.Sequential(nn.Linear(3, d), nn.GELU(), nn.Linear(d, d))
        s.enc = nn.TransformerEncoder(nn.TransformerEncoderLayer(d, 8, 4 * d, 0.0, batch_first=True, norm_first=True), L)
        s.out = nn.Linear(d, 384)
    def forward(s, f, a):
        h = s.inp(f) + s.pos + s.act(a / torch.tensor([30., 15., .5], device=a.device)).unsqueeze(1)
        return F.normalize(f + s.out(s.enc(h)), dim=-1)                          # residual on the current features
class WarpResidual(Predictor):                                                   # same net, but the residual is added to the warped features
    def forward(s, f, a):
        base = warp(f, a, best)
        h = s.inp(f) + s.pos + s.act(a / torch.tensor([30., 15., .5], device=a.device)).unsqueeze(1)
        return F.normalize(base + s.out(s.enc(h)), dim=-1)
def warp(f, a, sign):                                                             # shift the feature map by the head turn
    B = f.shape[0]; m = f.transpose(1, 2).reshape(B, 384, G, G)
    dx = sign[0] * a[:, 0] / FOV * 2; dy = sign[1] * a[:, 1] / FOV * 2           # fraction of the image width (grid coords are -1..1)
    th = torch.zeros(B, 2, 3, device=f.device); th[:, 0, 0] = 1; th[:, 1, 1] = 1; th[:, 0, 2] = -dx; th[:, 1, 2] = -dy
    g = F.affine_grid(th, m.shape, align_corners=False)
    return F.normalize(F.grid_sample(m, g, padding_mode="border", align_corners=False).reshape(B, 384, -1).transpose(1, 2), dim=-1)

def cos(p, y): return (p * y).sum(-1).mean(-1)                                    # per sample, mean over patches
def evaluate(fn, data, groups=True, n_groups=150):
    f, a, y, k = [t.to(dev) for t in data]
    with torch.no_grad(): p = torch.cat([fn(f[i:i + 256], a[i:i + 256]) for i in range(0, len(f), 256)])
    c = cos(p, y).cpu(); r = {"cos": round(float(c.mean()), 4)}
    if groups:                                                                    # SeeSaw's output: same 8 groups as the true next frame?
        from processing.grouping import cluster_patches
        ag = []
        for i in range(0, len(f), max(1, len(f) // n_groups)):
            lab, cen = cluster_patches(y[i].cpu().numpy(), 8)
            pl = (F.normalize(p[i], dim=-1).cpu().numpy() @ cen.T).argmax(1)
            ag.append(float((pl == lab).mean()))
        r["group_agree"] = round(st.mean(ag), 4)
    return r

# calibrate the warp's signs on training data (no learning, just which way the image moves)
best = max(((sx, sy) for sx in (1, -1) for sy in (1, -1)), key=lambda s: float(cos(warp(tr[0][:512].to(dev), tr[1][:512].to(dev), s), tr[2][:512].to(dev)).mean()))
print("warp signs", best)

# ---------- 4. train ----------
def train(cls, tag):
    torch.manual_seed(0); net = cls().to(dev); opt = torch.optim.AdamW(net.parameters(), 3e-4, weight_decay=0.05)
    f, a, y, _ = [t.to(dev) for t in tr]; EP = 80; sched = torch.optim.lr_scheduler.OneCycleLR(opt, 6e-4, total_steps=EP * ((len(f) + 63) // 64))
    hist = []
    for ep in range(EP):
        perm = torch.randperm(len(f), device=dev); net.train(); tot = 0
        for i in range(0, len(f), 64):
            b = perm[i:i + 64]; loss = (1 - cos(net(f[b], a[b]), y[b])).mean()
            opt.zero_grad(); loss.backward(); opt.step(); sched.step(); tot += float(loss) * len(b)
        net.eval()
        if ep % 20 == 19 or ep == 0:
            v = evaluate(lambda f_, a_: net(f_, a_), va, groups=False); hist.append((ep + 1, round(tot / len(f), 4), v["cos"])); print(tag, "epoch", ep + 1, "train loss", hist[-1][1], "val cos", v["cos"], flush=True)
    torch.save(net.state_dict(), SCRATCH / f"{tag}.pt"); return net, hist
net, hist = train(Predictor, "predictor"); net2, hist2 = train(WarpResidual, "warp_residual")

# ---------- 5. results ----------
res = {"data": {"sequences": len(meta), "train_pairs": len(tr[0]), "val_pairs": len(va[0]), "test_pairs(held-out room=street)": len(te[0])}, "params_M": round(sum(p.numel() for p in net.parameters()) / 1e6, 2), "train_history(epoch,loss,val_cos)": {"predictor": hist, "warp_residual": hist2}}
methods = {"copy (no change)": lambda f_, a_: f_, "warp (known head turn, no learning)": lambda f_, a_: warp(f_, a_, best), "learned predictor": lambda f_, a_: net(f_, a_), "warp + learned correction": lambda f_, a_: net2(f_, a_)}
for split, data in (("val: unseen sequences, seen rooms, 1 step", va), ("test: unseen room (street), 1 step", te)):
    res[split] = {n: evaluate(fn, data) for n, fn in methods.items()}
sub = lambda mask, d: tuple(t[mask] for t in d)
m4 = va_multi[3] == 4
res["val: 4 steps ahead in one go (from frame 0)"] = {n: evaluate(fn, sub(m4, va_multi)) for n, fn in methods.items()}
big = (va[1][:, 0].abs() >= 10); small = ~big
res["val 1 step, small turns (<10 deg)"] = {n: evaluate(fn, sub(small, va)) for n, fn in methods.items()}
res["val 1 step, big turns (>=10 deg)"] = {n: evaluate(fn, sub(big, va)) for n, fn in methods.items()}
x = va[0][:1].to(dev); ac = va[1][:1].to(dev); ts = []
for i in range(60):
    torch.cuda.synchronize(); t = time.perf_counter(); net(x, ac); torch.cuda.synchronize(); ts.append((time.perf_counter() - t) * 1000)
res["predictor_forward_ms_median"] = round(st.median(ts[10:]), 2)
(HERE / "results/wm_results.json").write_text(json.dumps(res, indent=2)); print(json.dumps(res, indent=2))
