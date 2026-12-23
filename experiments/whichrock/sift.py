"""The filter's own SIFT features (backend/climbs/relevance.py _features()) of every fetched photo: feat/<n>.npz."""
import json, os, sys
from multiprocessing import Pool
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import cv2, numpy as np
cv2.setNumThreads(1)
from climbs import relevance as R
def one(a):
    i, e = a
    f = R._features(Path(f"img/{e['pid']}/photos/{e['file']}"))
    if f is not None: np.savez(f"feat/{i}.npz", pts=f[0], des=f[1].astype(np.float16), shape=f[2])
    return f is not None
if __name__ == "__main__":
    os.makedirs("feat", exist_ok=True)
    E = json.load(open("index-sift.json"))
    with Pool(20) as p: print(sum(p.imap_unordered(one, list(enumerate(E)), chunksize=16)), "of", len(E), "have features")
