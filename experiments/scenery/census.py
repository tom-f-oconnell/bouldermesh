"""A census of a video's shots for scenery: for each shot, how long it is, how the camera moved (still, turning or
zooming on the spot, or moving through the scene with parallax), and what it shows (CLIP zero-shot on three frames).

    python census.py <video> <frames dir> <out.json>

Frames are taken at FPS a second, 480 across, into <frames dir> (kept, for contact sheets).
"""
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

FPS = 2.0
SHOT_ALIKE, SHOT_MATCHES = 0.85, 15          # as harvest.find_shots()
LABELS = {
    "landscape": "a wide landscape photo of mountains, a valley or a forest, with no people",
    "aerial": "an aerial drone photo looking down on a forest, boulders or a hillside",
    "wide_climb": "a wide photo of a climber on a boulder, with the forest or landscape around it visible",
    "boulder": "a photo of a boulder or rock face outdoors",
    "close_climb": "a close-up photo of a rock climber on rock, filling the frame",
    "hands": "a close-up photo of hands or feet on rock holds",
    "face": "a close-up of a person's face talking to the camera",
    "people": "people standing, sitting or walking outdoors",
    "gym": "an indoor climbing gym or a training board",
    "indoors": "the inside of a house, a car or a room",
    "text": "a title card, text, a logo or a graphic on a plain background",
    "dark": "a black or very dark image",
}


def small(g):
    a = cv2.resize(g, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
    sd = float(a.std())
    return (a - a.mean()) / sd if sd > 1.0 else None


def pair_motion(orb, bf, fa, fb, width):
    """Between two frames: (matches, kind, shift): kind "still", "turn" (a homography explains the matches: a camera
    that turned or zoomed, or a flat scene), "move" (it doesn't: parallax), or None if too few matches to say; shift is
    the median distance matched points moved, as a share of the frame's width."""
    (ka, da), (kb, db) = fa, fb
    if da is None or db is None or len(ka) < 30 or len(kb) < 30:
        return 0, None, 0.0
    m = [x for x in bf.knnMatch(da, db, k=2) if len(x) == 2 and x[0].distance < 0.75 * x[1].distance]
    if len(m) < 25:
        return len(m), None, 0.0
    pa = np.float32([ka[x[0].queryIdx].pt for x in m])
    pb = np.float32([kb[x[0].trainIdx].pt for x in m])
    F, fm = cv2.findFundamentalMat(pa, pb, cv2.FM_RANSAC, 1.5, 0.99)
    if F is None or fm is None or int(fm.sum()) < 20:
        return len(m), None, 0.0
    keep = fm.ravel().astype(bool)
    pa, pb = pa[keep], pb[keep]
    shift = float(np.median(np.linalg.norm(pb - pa, axis=1))) / width
    if shift < 0.004:
        return len(pa), "still", shift
    H, hm = cv2.findHomography(pa, pb, cv2.RANSAC, 2.5)
    share = float(hm.sum()) / len(pa) if hm is not None else 0.0
    return len(pa), ("turn" if share >= 0.8 else "move"), shift


def main():
    video, work, dest = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    work.mkdir(parents=True, exist_ok=True)
    if not any(work.glob("f*.jpg")):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-threads", "2", "-i", str(video), "-vf", f"fps={FPS:g},scale=480:-2",
                        "-q:v", "4", str(work / "f%05d.jpg")], check=True, timeout=3600)
    frames = sorted(work.glob("f*.jpg"))
    if not frames:
        raise SystemExit("no frames")
    orb = cv2.ORB_create(1000)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    shots, prev, prev_small, prev_feat = [], None, None, None
    for i, f in enumerate(frames):
        g = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
        if g is None:
            continue
        s = small(g)
        feat = orb.detectAndCompute(g, None)
        if s is None:                      # black or flat: stays with the shot before
            if shots:
                shots[-1]["frames"].append(i)
            else:
                shots.append({"frames": [i], "pairs": []})
            continue
        cut, got = True, None
        if prev is not None:
            got = pair_motion(orb, bf, prev_feat, feat, g.shape[1])
            alike = float((prev_small * s).mean())
            cut = alike < SHOT_ALIKE and got[0] < SHOT_MATCHES
        if cut or not shots:
            shots.append({"frames": [i], "pairs": []})
        else:
            shots[-1]["frames"].append(i)
            shots[-1]["pairs"].append(got)
        prev, prev_small, prev_feat = i, s, feat

    # what each shot of 2 s or more shows
    long = [s for s in shots if len(s["frames"]) >= 2 * FPS]
    probs = {}
    if long:
        import open_clip
        import torch
        torch.set_num_threads(3)
        cache = str(Path(__file__).resolve().parents[2] / "data" / "cache" / "models")
        model, _, prep = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k", cache_dir=cache)
        model.eval()
        from PIL import Image
        with torch.no_grad():
            text = model.encode_text(open_clip.get_tokenizer("ViT-B-32")(list(LABELS.values())))
            text = text / text.norm(dim=-1, keepdim=True)
            batch, owner = [], []
            for k, s in enumerate(long):
                fr = s["frames"]
                for j in sorted({fr[len(fr) // 6], fr[len(fr) // 2], fr[-1 - len(fr) // 6]}):
                    batch.append(prep(Image.open(frames[j]).convert("RGB")))
                    owner.append(k)
            out = []
            for b in range(0, len(batch), 64):
                e = model.encode_image(torch.stack(batch[b:b + 64]))
                e = e / e.norm(dim=-1, keepdim=True)
                out.append((100 * e @ text.T).softmax(dim=-1))
            p = torch.cat(out).numpy()
        owner = np.array(owner)
        for k in range(len(long)):
            probs[id(long[k])] = p[owner == k].mean(axis=0)

    res = []
    for s in shots:
        fr, pairs = s["frames"], s["pairs"]
        kinds = [k for _, k, _ in pairs]
        known = [k for k in kinds if k]
        rec = {"start": round(fr[0] / FPS, 1), "seconds": round(len(fr) / FPS, 1), "first": fr[0], "last": fr[-1],
               "still": kinds.count("still"), "turn": kinds.count("turn"), "move": kinds.count("move"), "unknown": kinds.count(None),
               # how far the picture travelled in all, in frame widths: a turn of about that many fields of view
               "travel": round(float(sum(sh for _, k, sh in pairs if k in ("turn", "move"))), 2)}
        if id(s) in probs:
            p = probs[id(s)]
            rec["labels"] = {name: round(float(x), 3) for name, x in zip(LABELS, p)}
            rec["label"] = list(LABELS)[int(p.argmax())]
        rec["camera"] = (None if len(known) < max(2, len(pairs) // 3) else
                         "move" if kinds.count("move") >= max(2, 0.3 * len(known)) else
                         "turn" if kinds.count("turn") >= max(2, 0.3 * len(known)) else "still")
        res.append(rec)
    dest.write_text(json.dumps({"video": video.name, "fps": FPS, "frames": len(frames), "shots": res}))
    print(video.name, len(frames), "frames,", len(res), "shots,", len(long), "of 2 s or more")


if __name__ == "__main__":
    main()
