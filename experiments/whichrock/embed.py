"""Embeds every fetched photo with each model: emb-<model>.npy, one unit row a photo of index.json's order."""
import json, sys, time
from pathlib import Path
import numpy as np, torch
from PIL import Image, ImageFile
from torch.utils.data import DataLoader, Dataset
ImageFile.LOAD_TRUNCATED_IMAGES = True
E = [e for e in json.load(open("photos.json")) if Path(f"img/{e['pid']}/photos/{e['file']}").exists()]
if len(sys.argv) > 1: E = E[:int(sys.argv[1])]
import open_clip, timm
import torchvision.transforms.v2 as T
clip, _, prep = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k")
dino = timm.create_model("vit_base_patch14_reg4_dinov2.lvd142m", pretrained=True, num_classes=0)
mega = torch.hub.load("gmberton/MegaLoc", "get_trained_model", trust_repo=True)
norm = T.Normalize((0.485, 0.456, 0.406), (0.229, 0.224, 0.225))
t = lambda n: T.Compose([T.ToImage(), T.Resize((n, n), antialias=True), T.ToDtype(torch.float32, scale=True), norm])
t518, t322 = t(518), t(322)
class DS(Dataset):
    def __len__(s): return len(E)
    def __getitem__(s, i):
        im = Image.open(f"img/{E[i]['pid']}/photos/{E[i]['file']}"); im.draft("RGB", (1036, 1036)); im = im.convert("RGB")
        return prep(im), t518(im), t322(im)
M = {"clip": clip, "dino": dino, "mega": mega}
for m in M.values(): m.eval().cuda()
def dinof(x):
    f = dino.forward_features(x); return torch.cat([f[:, 0], f[:, dino.num_prefix_tokens:].mean(1)], 1)
out, sec, t0 = {k: [] for k in ("clip", "dino", "mega")}, dict.fromkeys(M, 0.0), time.time()
with torch.inference_mode(), torch.autocast("cuda", torch.float16):
    for a, b, c in DataLoader(DS(), batch_size=48, num_workers=20, pin_memory=True):
        for k, x, f in (("clip", a, clip.encode_image), ("dino", b, dinof), ("mega", c, mega)):
            s = time.time(); y = f(x.cuda()).float(); torch.cuda.synchronize(); sec[k] += time.time() - s
            if k == "dino": y = torch.cat([torch.nn.functional.normalize(y[:, :768], dim=1), torch.nn.functional.normalize(y[:, 768:], dim=1)], 1)
            out[k].append(torch.nn.functional.normalize(y, dim=1).half().cpu().numpy())
for k, v in out.items(): np.save(f"emb-{k}.npy", np.concatenate(v))
json.dump(E, open("index.json", "w"))
print(len(E), "photos", round(time.time() - t0), "s;", {k: round(1000 * s / len(E), 1) for k, s in sec.items()}, "ms a photo; peak GB", torch.cuda.max_memory_allocated() / 1e9)
