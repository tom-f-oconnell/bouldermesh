"""Held-out photos one model finds and the other doesn't: counts, and contact sheets of what CLIP has and MegaLoc lacks."""
import json
import numpy as np
import cv2
from rank import E, Q, R, V, A, G, rid, rocks, ranks, dups
import sheets as X
P = [q for q in Q if q["kind"] == "page"]; F = [q for q in Q if q["kind"] == "frame"]
def score(m, q):
    v = V[m]; s = v @ v[q["i"]]; s[q["out"] + dups.get(str(q["i"]), [])] = -9; return s
for name, qs in (("page photos", P), ("video frames", F)):
    r = {m: ranks(v, qs)[0] for m, v in V.items()}; c, d, m = r["CLIP ViT-B/32"], r["DINOv2 ViT-B"], r["MegaLoc"]
    for n in (1, 5, 10, 50): print(f"{name} ({len(qs)}), first {n}: both {((c<=n)&(m<=n)).sum()}, only MegaLoc {((c>n)&(m<=n)).sum()}, only CLIP {((c<=n)&(m>n)).sum()}, neither {((c>n)&(m>n)).sum()}; only DINOv2 against MegaLoc {((d<=n)&(m>n)).sum()}; either of CLIP and MegaLoc {100*((c<=n)|(m<=n)).mean():.0f}%")
    # half the list from each, against all of it from MegaLoc
    for n in (10, 50): print(f"  a list of {n}: MegaLoc's {100*(m<=n).mean():.1f}%; {n - n//5} of its and {n//5} of CLIP's at least {100*((m<=n-n//5)|(c<=n//5)).mean():.1f}%; with DINOv2's {100*((m<=n-n//5)|(d<=n//5)).mean():.1f}%")
    if name == "page photos": rc, rm, rd = c, m, d
sel = [k for k in np.argsort(-rm) if rc[k] <= 10 and rm[k] > 10]
print(len(sel), "page photos in CLIP's first 10 and not MegaLoc's:")
tiles = []
for k in sel:
    q = P[k]; me = rid[q["rock"]]; sc, sm = score("CLIP ViT-B/32", q), score("MegaLoc", q); own = np.where(R == me, 1, 0) == 1
    oc, om, t = int(np.argmax(np.where(own, sc, -9))), int(np.argmax(np.where(own, sm, -9))), int(np.argmax(np.where(~own, sm, -9)))
    print(f"  CLIP {rc[k]} MegaLoc {rm[k]} DINOv2 {rd[k]}  placed {q['placed']}  {(E[q['i']]['title'] or '')[:44]!r} [{'/'.join(A[q['rock']][-2:])}]")
    bar = np.zeros((36, 1200, 3), np.uint8)
    for x, a, b in ((0, f"held out: {(E[q['i']]['title'] or '')[:32]}", "/".join(A[q['rock']][-1:])), (300, f"CLIP rank {rc[k]}: own rock by CLIP", ""), (600, f"MegaLoc rank {rm[k]}: own by MegaLoc", ""), (900, "MegaLoc's first, another rock", "/".join(A[rocks[R[t]]][-1:]) or rocks[R[t]])):
        for y, z in ((14, a), (31, b)): cv2.putText(bar, z.encode("ascii", "replace").decode(), (x + 3, y), 0, .42, (255, 255, 255), 1, cv2.LINE_AA)
    tiles.append(np.vstack([bar, np.hstack([X.im(q["i"]), X.im(oc), X.im(om), X.im(t)])]))
if tiles: cv2.imwrite("clip-only.jpg", np.vstack(tiles[:14]), [1, 82]); cv2.imwrite("clip-only2.jpg", np.vstack(tiles[14:28]), [1, 82]) if len(tiles) > 14 else None
