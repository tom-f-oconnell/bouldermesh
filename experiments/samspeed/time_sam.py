#!/usr/bin/env python3
"""How long SAM 3D Body takes a frame on a device, loaded and called as a body job does (backend/body.py's Sam): the
question behind body jobs refusing to run without a CUDA GPU (body.sam_device()).

In the machines' image, which has SAM's code, with its weights' folder (model.ckpt, assets/mhr_model.pt) mounted:

    docker run --rm --memory 24g --memory-swap 24g --pids-limit 512 --cpus 8 --entrypoint python3 \\
        -v $PWD/experiments/samspeed:/exp:ro -v <weights folder>:/weights:ro bouldermesh:gpu \\
        /exp/time_sam.py /weights --device cpu --threads 8

(add --gpus all and --device cuda for a GPU). Anywhere else (a Mac: --device cpu or mps), with a Python that has torch
and SAM's requirements, its code and DINOv3's cloned, and this repository:

    SAM3D_CODE=<sam-3d-body clone> DINOV3_CODE=<dinov3 clone> python3 experiments/samspeed/time_sam.py <weights folder> \\
        --device mps --backend backend

SAM's code names CUDA outright in eight places (its estimator and its model move each frame "to cuda"), so as it is
it runs on nothing else: for another device this times a copy with those changed to the model's own device.

Prints a line of JSON: seconds to load, and a frame's seconds (the first, then the median of the rest) with its body
decoder alone, as a body job runs most frames, and with its hand decoder too (--full), as it runs a full-size clip's.
The picture is SAM's own sample unless one is given; the box is the whole picture, which costs what any box does (the
crop is resized to one size).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

# SAM's code at the image's commit (b5c765a): where it says CUDA whatever device the model is on
ANYWHERE = {"sam_3d_body/sam_3d_body_estimator.py": [('recursive_to(batch, "cuda")', "recursive_to(batch, self.device)", 1)],
            "sam_3d_body/models/meta_arch/sam3d_body.py": [
                (".cuda()", ".to(next(self.parameters()).device)", 5),
                ('recursive_to(batch_lhand, "cuda")', "recursive_to(batch_lhand, next(self.parameters()).device)", 1),
                ('recursive_to(batch_rhand, "cuda")', "recursive_to(batch_rhand, next(self.parameters()).device)", 1)]}


def anywhere(code: str) -> str:
    """A copy of SAM's code that runs on the model's device, whichever it is."""
    copy = Path(tempfile.mkdtemp(prefix="sam-anywhere-")) / "sam-3d-body"
    shutil.copytree(code, copy, ignore=shutil.ignore_patterns("assets", "notebook", ".git"))
    for name, changes in ANYWHERE.items():
        text = (copy / name).read_text()
        for old, new, count in changes:
            if text.count(old) != count:
                raise SystemExit(f"{name} isn't the code this was written for: {old!r} is in it {text.count(old)} times, not {count}")
            text = text.replace(old, new)
        (copy / name).write_text(text)
    return str(copy)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("weights", type=Path)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--threads", type=int, default=0, help="torch's threads on the CPU (0: its own choice)")
    ap.add_argument("--frames", type=int, default=6)
    ap.add_argument("--full", action="store_true", help="time its hand decoder's frames too")
    ap.add_argument("--image", type=Path)
    ap.add_argument("--backend", type=Path, default=Path("/app/backend"))
    args = ap.parse_args()
    sys.path.insert(0, str(args.backend))
    import cv2
    import numpy as np
    import torch

    import body
    if args.threads:
        torch.set_num_threads(args.threads)
    image = args.image or Path(body.SAM_CODE, "notebook", "images", "dancing.jpg")
    if args.device != "cuda":
        body.SAM_CODE = anywhere(body.SAM_CODE)
    rgb = cv2.cvtColor(cv2.imread(str(image)), cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    box = np.array([0, 0, w, h], np.float32)
    t = time.time()
    sam = body.Sam(args.weights, args.device)
    out = {"device": args.device, "threads": torch.get_num_threads(), "cores": os.cpu_count(), "torch": torch.__version__,
           "image": [w, h], "load_s": round(time.time() - t, 1)}
    if args.device == "cuda":
        out["gpu"] = torch.cuda.get_device_name(0)

    def wait() -> None:      # a GPU's work is done when it says so, not when the call returns
        if args.device == "cuda":
            torch.cuda.synchronize()
        elif args.device == "mps":
            torch.mps.synchronize()
    for kind in ("body", "full") if args.full else ("body",):
        took = []
        for _ in range(args.frames):
            t = time.time()
            res = sam.est.process_one_image(rgb, bboxes=box, cam_int=None, inference_type=kind)
            wait()
            took.append(time.time() - t)
            print(f"{kind}: {took[-1]:.2f} s{'' if res else ' (no body found)'}", file=sys.stderr, flush=True)
        out[kind] = {"first_s": round(took[0], 2), "median_s": round(statistics.median(took[1:] or took), 2), "frames": len(took)}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
