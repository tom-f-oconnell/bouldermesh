"""How often the right rock is among the first N by each model's vectors."""
import collections, json
from pathlib import Path
import numpy as np
E, Q, A = json.load(open("index.json")), json.load(open("queries.json")), json.load(open("areas.json"))
dups = json.load(open("dups.json")) if Path("dups.json").exists() else {}     # near-copies (copies.py)
rocks = sorted({e["rock"] for e in E}); rid = {r: k for k, r in enumerate(rocks)}
R = np.array([rid[e["rock"]] for e in E]); G = np.array([e["group"] for e in E])
ar = np.array([hash(tuple(A[r][:3])) if len(A[r]) >= 3 else -k - 1 for k, r in enumerate(rocks)]); size = collections.Counter(ar.tolist())
lf = [tuple(A[r]) for r in rocks]
def load(m):
    v = np.load(f"emb-{m}.npy").astype(np.float32)
    if m.startswith("dino"): v = v[:, :768]
    return v / np.linalg.norm(v, axis=1, keepdims=True)
V = {"CLIP ViT-B/32": load("clip"), "DINOv2 ViT-B": load("dino"), "MegaLoc": load("mega")}
def ranks(v, qs, use=None):
    out, outa, na = [], [], []
    for q in qs:
        s = v @ v[q["i"]]; s[q["out"] + dups.get(str(q["i"]), [])] = -9
        if use is not None: s[~use] = -9
        best = np.full(len(rocks), -9.0, np.float32); np.maximum.at(best, R, s)
        me = rid[q["rock"]]; ok = best[me] > -9
        out.append(1 + int((best > best[me]).sum()) if ok else 9999)
        same = ar == ar[me]
        if same.sum() >= 11: outa.append(1 + int((best[same] > best[me]).sum()) if ok else 9999); na.append(int(same.sum()))
    return np.array(out), np.array(outa), na
if __name__ == "__main__":
    for kind, sel in (("page photos", [q for q in Q if q["kind"] == "page"]), ("page photos the mesh placed", [q for q in Q if q["kind"] == "page" and q["placed"]]), ("video frames", [q for q in Q if q["kind"] == "frame"])):
        for use, un in ((None, "all"), (G != "web", "no web photos in the index")) if kind == "page photos" else ((None, "all"),):
            print(f"\n{kind}, {un}: {len(sel)} photos of {len({q['rock'] for q in sel})} rocks, among {len(rocks)} rocks")
            for m, v in V.items():
                r, ra, na = ranks(v, sel, use)
                print(f"  {m:14s} first 1: {100*np.mean(r<=1):.0f}%  10: {100*np.mean(r<=10):.0f}%  50: {100*np.mean(r<=50):.0f}%   same area ({len(ra)} photos, areas of {min(na)}-{max(na)}): 1: {100*np.mean(ra<=1):.0f}% 10: {100*np.mean(ra<=10):.0f}% 50: {100*np.mean(ra<=50):.0f}%")
