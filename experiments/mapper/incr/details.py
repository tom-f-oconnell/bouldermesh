"""Moved to backend/holddetail.py (Dec 4, 2026), where the app's detail pass runs it: this keeps the experiment's
`import details` working."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
import holddetail  # noqa: E402

globals().update({k: v for k, v in vars(holddetail).items() if not k.startswith("__")})
