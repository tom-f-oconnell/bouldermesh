"""Contact sheets of held-out page photos MegaLoc ranks past 50 (and a sample ranked 2-50): the photo, the nearest of its own rock, the first rock's."""
import json, sys
import cv2, numpy as np
from rank import E, Q, R, V, A, rid, rocks
dups = json.load(open("dups.json")); v = V["MegaLoc"]; rows = []
for q in Q:
    if q["kind"] != "page": continue
    s = v @ v[q["i"]]; s[q["out"] + dups.get(str(q["i"]), [])] = -9
    best = np.full(len(rocks), -9.0, np.float32); np.maximum.at(best, R, s); me = rid[q["rock"]]
    r = 1 + int((best > best[me]).sum()); own = int(np.argmax(np.where(R == me, s, -9))); top = int(np.argmax(np.where(R != me, s, -9)))
    rows.append((r, q["i"], own, top, float(s[own]), float(s[top])))
json.dump(rows, open("ranks.json", "w"))
def im(i, w=300, h=225):
    a = cv2.imread(f"img/{E[i]['pid']}/photos/{E[i]['file']}"); f = min(w / a.shape[1], h / a.shape[0]); a = cv2.resize(a, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    b = np.zeros((h, w, 3), np.uint8); b[:a.shape[0], :a.shape[1]] = a; return b
def sheet(sel, out):
    tiles = []
    for r, i, own, top, so, st in sel:
        t = np.hstack([im(i), im(own), im(top)]); bar = np.zeros((34, t.shape[1], 3), np.uint8)
        for x, txt in ((0, f"{(E[i]['title'] or '')[:30]} [{A[E[i]['rock']][-1] if A[E[i]['rock']] else ''}]"), (300, f"rank {r} own {so:.2f}"), (600, f"1st other {st:.2f} {rocks[R[top]][-28:]}")): cv2.putText(bar, txt.encode('ascii', 'replace').decode(), (x + 3, 22), 0, .42, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(np.vstack([bar, t]))
    if len(tiles) % 2: tiles.append(np.zeros_like(tiles[0]))
    cv2.imwrite(out, np.vstack([np.hstack(tiles[k:k + 2]) for k in range(0, len(tiles), 2)]), [1, 82])
rng = np.random.default_rng(3); far = [x for x in rows if x[0] > 50]; mid = [x for x in rows if 1 < x[0] <= 50]
print(len(far), "past 50;", len(mid), "from 2 to 50")
sheet([far[k] for k in rng.permutation(len(far))[:16]], "far.jpg"); sheet([mid[k] for k in rng.permutation(len(mid))[:16]], "mid.jpg")
