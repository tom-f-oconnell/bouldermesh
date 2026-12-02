"""VGGT's depth for hold regions' windows: run inside the app's GPU image (holddetail's `vggt` variant; vggt_fuse.py
makes meshes of what this writes).

For each run folder given (ROOT/runs/<mesh>/<region>/full-<part>, or wide-<part> for vggtw-<part>), its windows (dense/images/*.png, a region's photos
cut square round it at their own size) go through VGGT together, as it loads photos (518 pixels wide), and
../vggt-<part>/pred.npz gets, a window: depth [n, 518, 518] and its confidence, VGGT's own cameras, and the files' names
in order; seconds.json how long the windows took.

    python3 vggt_run.py <list file of run folders>
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from vggt.models.vggt import VGGT
from vggt.utils.load_fn import load_and_preprocess_images
from vggt.utils.pose_enc import pose_encoding_to_extri_intri

runs = [Path(x) for x in Path(sys.argv[1]).read_text().split()]
device = "cuda"
model = VGGT.from_pretrained("facebook/VGGT-1B", cache_dir="/hf").eval().to(device)
half = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
for run in runs:
    out = run.parent / run.name.replace("full-", "vggt-").replace("wide-", "vggtw-")
    out.mkdir(exist_ok=True)
    if (out / "pred.npz").exists():
        continue
    files = sorted(run / "dense" / "images" / s["file"] for s in json.loads((run / "run.json").read_text())["shots"])
    try:
        t0 = time.time()
        imgs = load_and_preprocess_images([str(f) for f in files]).to(device)
        with torch.no_grad(), torch.autocast(device_type="cuda", dtype=half):
            pred = model(imgs)
        ext, intr = pose_encoding_to_extri_intri(pred["pose_enc"], imgs.shape[-2:])
        torch.cuda.synchronize()
        secs = time.time() - t0
        np.savez_compressed(out / "pred.npz", depth=pred["depth"][0, ..., 0].float().cpu().numpy().astype(np.float32),
                            conf=pred["depth_conf"][0].float().cpu().numpy().astype(np.float32),
                            ext=ext[0].float().cpu().numpy(), intr=intr[0].float().cpu().numpy(), files=np.array([f.name for f in files]),
                            size=np.array(imgs.shape[-2:]))
        (out / "seconds.json").write_text(json.dumps({"vggt": round(secs, 2), "windows": len(files),
                                                      "gpu_mb": round(torch.cuda.max_memory_allocated() / 1e6)}))
        print(out, len(files), "windows", f"{secs:.1f}s", flush=True)
    except Exception as e:
        print(out, "FAILED", type(e).__name__, e, flush=True)
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
