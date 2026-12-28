import sys
from pathlib import Path
base = Path(sys.argv[0]).resolve().parent
sys.path[:0] = [str(base / "modules" / "runtat"), str(base)]
from app import launch
launch()
