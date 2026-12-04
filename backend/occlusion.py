"""Find people in photos, so that reconstruction can ignore them.

Climbers and spotters are in nearly every photo of a boulder problem, and left alone they get
painted onto the rock as texture. Needs torch + torchvision (optional): a DeepLabV3 MobileNetV3
segmentation model, a 42 MB download the first time. On a GPU with room, if torch has CUDA (the
machines' image), else on the CPU: 0.4 s a photo there at 4 threads, nearly all of it the model
(PEOPLE_GPU=0 keeps it on the CPU). design.md has the measurements behind how this is used.
"""
from __future__ import annotations

import importlib.util
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import cores

Log = Callable[[str], None]
Progress = Callable[..., None]   # progress(fraction, detail)
PHOTO_EXT = {".jpg", ".jpeg", ".png"}
HOLDS = "holds.json"     # beside the masks: the part of each photo that's a hold being captured and the wall round it (phonedata.hold_discs())
SHARES = "people.json"   # the share of each photo that is people, next to its masks
GPU_MIN_FREE_MB = 1500   # free GPU memory it wants before using one: the model's own peak is a few hundred MB
GPU_BATCH = 8           # photos of one size the model takes at once on a GPU
WARP_BYTES_A_PIXEL = 12  # warp_masks()'s memory a thread, by the undistorted photo's pixels: its mask, the maps, the new one
GB_A_THREAD = 0.4       # memory a thread reading a photo or writing its mask takes, at most (24 MP photos)
_model = None
_where = None            # "cuda" or "cpu": where the model is, once loaded
_gpu_wanted = True       # False while write_masks() was told to keep off the GPU


def available() -> bool:
    have = lambda m: importlib.util.find_spec(m) is not None  # noqa: E731
    return all(have(m) for m in ("torch", "torchvision", "numpy", "cv2", "PIL"))


def _device(log: Log) -> str:
    """Where the model should run: a GPU if torch can use one and it has room, else the CPU."""
    import torch
    if not _gpu_wanted or os.environ.get("PEOPLE_GPU", "1") == "0" or not torch.cuda.is_available():
        return "cpu"
    try:
        free = torch.cuda.mem_get_info()[0] // 2 ** 20
    except RuntimeError as e:
        log(f"occlusion: the GPU can't be used ({e}): finding people on the CPU")
        return "cpu"
    if free < GPU_MIN_FREE_MB:
        log(f"occlusion: only {free} MB of GPU memory free, and it wants {GPU_MIN_FREE_MB}: finding people on the CPU")
        return "cpu"
    return "cuda"


def _load(log: Log):
    global _model, _where
    if _model is None:
        import torch
        from torchvision.models.segmentation import DeepLabV3_MobileNet_V3_Large_Weights, deeplabv3_mobilenet_v3_large
        from climbs.common import CACHE_DIR
        torch.hub.set_dir(str(CACHE_DIR.parent / "models"))
        _where = _device(log)
        log(f"occlusion: loading the person segmentation model (a 42 MB download the first time), on the {'GPU' if _where == 'cuda' else 'CPU'}")
        weights = DeepLabV3_MobileNet_V3_Large_Weights.COCO_WITH_VOC_LABELS_V1
        _model = (deeplabv3_mobilenet_v3_large(weights=weights).eval().to(_where), weights.transforms(),
                  weights.meta["categories"].index("person"))
        if _where == "cpu":
            _cpu_threads()
    return _model


def _cpu_threads() -> None:
    """torch's threads held to the cores this process is given: it starts one a core of the machine otherwise, all 48
    in a container given 6."""
    import torch
    import cores
    torch.set_num_threads(cores.cpu_budget())


def release() -> None:
    """Let go of the model if it's on a GPU, so that the steps after have the memory; the next mask loads it again."""
    global _model, _where
    if _where == "cuda":
        import torch
        _model = _where = None
        torch.cuda.empty_cache()


def _read(path: Path, log: Log):
    """A photo as the model takes it (a tensor, made smaller), and its size."""
    from PIL import Image
    _, prep, _ = _load(log)
    with Image.open(path) as im:
        im = im.convert("RGB")
        return prep(im), im.size


def _found(xs: list, log: Log) -> list:
    """Where the model finds people in each of xs (_read()'s tensors, all of one shape): bool arrays the size of the
    tensors."""
    global _model, _where
    import torch
    model, prep, person = _load(log)
    x = torch.stack(xs)
    try:
        with torch.no_grad():
            return list(model(x.to(_where))["out"].argmax(1).cpu().numpy() == person)
    except RuntimeError as e:      # the GPU ran out of memory, or was lost: these photos and the rest on the CPU
        if _where != "cuda":
            raise
        log(f"occlusion: the GPU failed ({str(e).splitlines()[0][:200]}): carrying on with the CPU")
        model = model.to("cpu")
        _model, _where = (model, prep, person), "cpu"
        torch.cuda.empty_cache()
        _cpu_threads()
        with torch.no_grad():
            return list(model(x)["out"].argmax(1).numpy() == person)


def _full(found, size: tuple[int, int], grow: float = 0.02):
    """_found()'s mask of a photo made the photo's size, and grown by `grow` of its longer side, as the model's edges
    run right along people's silhouettes."""
    import cv2
    mask = cv2.resize(found.astype("uint8"), size, interpolation=cv2.INTER_NEAREST)
    k = max(3, int(grow * max(size)) | 1)
    return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)


def person_mask(path: Path, log: Log, grow: float = 0.02):
    """Where the people are in a photo: a bool array the size of the image.

    Args:
        grow: dilate by this share of the image's longer side, as the model's edges run right
            along people's silhouettes.
    """
    x, size = _read(path, log)
    return _full(_found([x], log)[0], size, grow)


def without_holds(mask, discs: list):
    """A people mask with what it has of the holds being captured taken out: gym holds are taken for people (all 11
    photos of the first capture of a big one).

    Args:
        discs: [[u, v, radius]] in the photo's pixels (phonedata.hold_discs()).
    """
    import cv2
    import numpy as np
    keep = np.zeros(mask.shape, np.uint8)
    for u, v, r in discs:
        cv2.circle(keep, (int(round(u)), int(round(v))), max(1, int(round(r))), 1, -1)
    return mask & (keep == 0)


def write_masks(images: Path, out: Path, name_for: Callable[[Path], str], log: Log,
                progress: Progress | None = None, gpu: bool = True) -> dict[str, float]:
    """Write a mask for every photo, 0 where there are people and 255 elsewhere, and the share of
    each photo that is people to out/people.json. A mask newer than its photo is kept as it is. Where out/holds.json says
    which part of a photo is a hold being captured, nothing there is taken for a person.

    Args:
        name_for: mask file name for a photo.
        gpu: False to keep off the GPU even if there's one with room.

    Returns:
        The share of each photo that is people, by file name.
    """
    global _gpu_wanted
    import json

    import cv2
    import numpy as np
    if gpu != _gpu_wanted:      # a model loaded for the other device is loaded again where it's wanted
        _gpu_wanted = gpu
        if _where == "cuda" and not gpu:
            release()
    out.mkdir(parents=True, exist_ok=True)
    photos = sorted(p for p in images.iterdir() if p.suffix.lower() in PHOTO_EXT and not p.name.endswith(".mask.png"))
    record, holds = out / SHARES, out / HOLDS
    shares = json.loads(record.read_text()) if record.exists() else {}
    discs = json.loads(holds.read_text()) if holds.exists() else {}
    since = lambda p: max(p.stat().st_mtime, holds.stat().st_mtime if p.name in discs else 0)  # noqa: E731
    todo = [p for p in photos if not ((out / name_for(p)).exists() and (out / name_for(p)).stat().st_mtime >= since(p)
                                     and p.name in shares)]
    if len(todo) < len(photos):
        log(f"occlusion: {len(photos) - len(todo)} of {len(photos)} photos already have a mask")
    if todo:
        _load(log)      # before the threads that read photos for it
    threads = cores.photo_threads(GB_A_THREAD)

    def save(p: Path, found, size: tuple[int, int]) -> float:
        mask = _full(found, size)
        if p.name in discs:
            mask = without_holds(mask, discs[p.name])
        cv2.imwrite(str(out / name_for(p)), np.where(mask, 0, 255).astype(np.uint8))
        return float(mask.mean())

    saving: deque = deque()
    done = [0]

    def collect(keep: int) -> None:
        """Take in the masks written, until at most `keep` are still being written."""
        while len(saving) > keep:
            p, job = saving.popleft()
            shares[p.name] = job.result()
            done[0] += 1
            if progress:
                progress(done[0] / max(1, len(todo)), f"{done[0]} of {len(todo)} photos")
            if done[0] % 20 == 0:   # so an interrupted run keeps what it did
                record.write_text(json.dumps(shares))

    def run(batch: list) -> None:
        for (p, (_, size)), found in zip(batch, _found([x for _, (x, _) in batch], log)):
            saving.append((p, pool.submit(save, p, found, size)))
        collect(2 * threads)

    # photos read ahead on threads and masks written on others, while the model takes a batch of photos of one size at
    # a time on a GPU, or one on the CPU (whose own threads it uses)
    batch: list = []
    with ThreadPoolExecutor(threads) as pool:
        for p, x in zip(todo, cores.each(lambda p: _read(p, log), todo, threads)):
            most = GPU_BATCH if _where == "cuda" else 1
            if batch and (len(batch) >= most or x[0].shape != batch[0][1][0].shape):
                run(batch)
                batch = []
            batch.append((p, x))
        if batch:
            run(batch)
        collect(0)
    record.write_text(json.dumps(shares))
    if todo:
        release()
    return {p.name: shares[p.name] for p in photos}


def warp_masks(first: Path, cameras: list[dict], undistorted: list[dict], out: Path, name_for: Callable[[Path], str],
               log: Log, progress: Progress | None = None) -> list[str]:
    """The masks of undistorted photos, made from the masks of the photos as taken (write_masks()'s, in `first` as
    <photo name>.png) by moving each pixel as COLMAP's undistorter moved the photo's: no second look for people, and
    the dense steps leave out exactly what the features did. Written to out/ as write_masks() writes them, with
    their shares in out/people.json, so that write_masks() on out/ afterwards does only the photos this couldn't.

    Args:
        cameras: the model's photos as placed, each with its lens (orientation.read_cameras() of the model).
        undistorted: the same of the undistorted model (dense/sparse), whose lenses have no distortion.
        name_for: the mask's file name for an undistorted photo.

    Returns:
        The undistorted photos it wrote no mask for: no first mask, a lens model it doesn't know, or sizes that
        don't fit the lens.
    """
    import json

    import cv2
    import numpy as np
    import undistort
    before = {c["name"]: c.get("lens") for c in cameras}
    out.mkdir(parents=True, exist_ok=True)
    record = out / SHARES
    shares = json.loads(record.read_text()) if record.exists() else {}

    def one(c: dict) -> float | None:
        """Warp one photo's mask: the share of it that is people, or None where it can't be."""
        name, new, old = c["name"], c.get("lens"), before.get(c["name"])
        mask = cv2.imread(str(first / f"{name}.png"), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        try:
            if mask is None or not new or not old or (mask.shape[1], mask.shape[0]) != (old["width"], old["height"]):
                raise ValueError("no mask of the photo as taken, or it doesn't fit its lens")
            mx, my = undistort.maps(old, new)
        except ValueError:
            return None
        warped = cv2.remap(mask, mx, my, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        warped = np.where(warped > 127, 255, 0).astype(np.uint8)
        cv2.imwrite(str(out / name_for(Path(name))), warped)
        return float((warped == 0).mean())

    pixels = max((c["lens"]["width"] * c["lens"]["height"] for c in undistorted if c.get("lens")), default=0)
    left = []
    for i, (c, share) in enumerate(zip(undistorted, cores.each(one, undistorted, cores.photo_threads(pixels * WARP_BYTES_A_PIXEL / 1e9)))):
        if progress:
            progress((i + 1) / max(1, len(undistorted)), f"{i + 1} of {len(undistorted)} photos")
        if share is None:
            left.append(c["name"])
        else:
            shares[c["name"]] = share
    record.write_text(json.dumps(shares))
    return left
