"""Contact sheets of the photos the SIFT check gives to another rock: the photo, its own rock's nearest, the photo it matched."""
import json, pickle
import cv2, numpy as np
import sheets as X
from rank import E, Q, R, V, A, rid, rocks
short, M = {}, {}
for p in (0, 1, 2):
    a, b, _ = pickle.load(open(f"short-{p}.pkl", "rb")); short.update(a); M.update(b)
own = {i: (o, so) for _, i, o, _, so, _ in X.rows}; rock = {q["i"]: q["rock"] for q in Q}; sel = []
for i, g in short.items():
    hits = sorted(((M[i, j][0], M[i, j][1], j, r) for r, js in g.items() for j, _ in js if M[i, j][0] >= 16 and M[i, j][1] >= .05), reverse=True)
    if hits and hits[0][3] != rid[rock[i]]: sel.append((hits[0][0], i, own[i][0], hits[0][2], len({h[3] for h in hits}), list(g).index(hits[0][3]) + 1))
sel.sort(reverse=True); print(len(sel), [(s[0], s[4], s[5]) for s in sel])
name = lambda r: "/".join(A[r][-2:]) or r
def sheet(sel, out):
    tiles = []
    for n, (k, i, o, j, nr, at) in enumerate(sel):
        t = np.hstack([X.im(i), X.im(o), X.im(j)]); bar = np.zeros((40, t.shape[1], 3), np.uint8)
        cv2.putText(bar, f"{k} inliers, {nr} rocks matched. own: {name(rock[i])}"[:105], (3, 16), 0, .42, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(bar, f"matched (rank {at}): {name(rocks[R[j]])}"[:105], (3, 34), 0, .42, (255, 220, 160), 1, cv2.LINE_AA); tiles.append(np.vstack([bar, t]))
    if len(tiles) % 2: tiles.append(np.zeros_like(tiles[0]))
    cv2.imwrite(out, np.vstack([np.hstack(tiles[k:k + 2]) for k in range(0, len(tiles), 2)]), [1, 82])
sheet(sel[:18], "wrong1.jpg"); sheet(sel[18:36], "wrong2.jpg")
