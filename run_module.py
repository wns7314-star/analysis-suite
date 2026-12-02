"""Start a registered module with its own import path and working directory."""
import os
import sys
import runpy
from pathlib import Path
base = Path(__file__).resolve().parent
sys.path.insert(0,str(base))
from suite.boot import setup_runtime

if __name__ == '__main__':
    setup_runtime()
    entry = Path(sys.argv.pop(1)).resolve()
    sys.path.insert(0,str(entry.parent))
    sys.argv[0] = str(entry)
    runpy.run_path(str(entry),run_name='__main__')
