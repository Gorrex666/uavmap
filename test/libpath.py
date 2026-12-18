"""Puts the app's folder and its lib/ (the Python files) on the path: tests and the tools here
import it first (import libpath)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "lib"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
