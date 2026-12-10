# LightGlue and ALIKED, as carried here

`lightglue.py`, `utils.py` and `aliked.py` are from https://github.com/cvg/LightGlue at commit
`5a650c444718caffc2669dc0094cde908f42dd73` (Oct 26, 2026), under the Apache License 2.0 (`LICENSE`).
`aliked.py` there is from https://github.com/Shiaoming/ALIKED, under the BSD 3-Clause License in its header.

Changes made for BoulderMesh (Dec 9, 2026), so that nothing beyond torch and torchvision is needed:

- `utils.py`: `ImagePreprocessor` resizes with `torch.nn.functional.interpolate` in place of kornia's `resize`.
- `aliked.py`: a grey image is made three-channel with `repeat` in place of kornia's `grayscale_to_rgb`.
- The package's other extractors (SuperPoint, DISK, SIFT, DoGHardNet) and its drawing helpers are left out.

The weights are fetched by `torch.hub` at first use, from the two projects' own GitHub pages: `aliked-n16.pth` (3 MB)
and `aliked_lightglue.pth` (48 MB, LightGlue release v0.1_arxiv).
