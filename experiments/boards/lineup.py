"""The line-up of a board's picture with its layout: the site's own now (backend/boardlineup.py), here for the pilot's
scripts by its old name.

    python3 lineup.py <table.json> <picture> [<overlay out.jpg>] [--size 12x12]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from boardlineup import *  # noqa: E402,F401,F403

if __name__ == "__main__":
    import cv2

    import layout as layout_mod
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    size = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--size"), "12x12")
    board = layout_mod.load(Path(args[0]), size)
    picture = cv2.imread(args[1])
    r = lineup(picture, board)  # noqa: F405
    print({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if k not in ("H", "match", "P")})
    if len(args) > 2:
        cv2.imwrite(args[2], overlay(picture, board, r), [cv2.IMWRITE_JPEG_QUALITY, 88])  # noqa: F405
