"""ALIKED keypoints and the LightGlue matcher, as joinmodels.py uses them: three files of https://github.com/cvg/LightGlue
(commit 5a650c4, Apache 2.0: LICENSE; aliked.py is from https://github.com/Shiaoming/ALIKED, BSD 3-Clause, as its header
says), carried here so that machines need nothing installed beyond torch and torchvision. Changed only where NOTICE.md
says. Their weights aren't here: torch.hub fetches them the first time (about 50 MB)."""
from .aliked import ALIKED  # noqa: F401
from .lightglue import LightGlue  # noqa: F401
from .utils import numpy_image_to_torch, rbd  # noqa: F401
