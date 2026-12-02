import sys
from pathlib import Path
base = Path(sys.argv[0]).resolve().parent
sys.path.insert(0, str(base))
from suite.boot import launch_tool
launch_tool("excel_insight")
