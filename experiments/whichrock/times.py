"""How long the SIFT check takes a photo and a pair on one core, and MegaLoc on two CPU threads."""
import sys, time, json
import numpy as np, torch, cv2
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from climbs import relevance as RR
cv2.setNumThreads(1); torch.set_num_threads(2)
E = json.load(open("index.json")); ps = [Path(f"img/{e['pid']}/photos/{e['file']}") for e in E if e["group"] == "page"][::97][:24]
t = time.process_time(); f = [RR._features(p) for p in ps]; a = (time.process_time() - t) / len(ps)
f = [x for x in f if x is not None]; pr = [(x, y) for i, x in enumerate(f) for y in f[i + 1:i + 5]]
t = time.process_time(); [RR.match(x, y) for x, y in pr]; b = (time.process_time() - t) / len(pr)
print(f"one core: SIFT features {1000*a:.0f} ms a photo, matching {1000*b:.0f} ms a pair ({len(pr)} pairs)")
m = torch.hub.load("gmberton/MegaLoc", "get_trained_model", trust_repo=True).eval(); x = torch.zeros(1, 3, 322, 322)
with torch.inference_mode():
    m(x); t = time.time(); [m(x) for _ in range(5)]; print(f"MegaLoc on 2 CPU threads {1000*(time.time()-t)/5:.0f} ms a photo")
import resource; print("peak memory GB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)
