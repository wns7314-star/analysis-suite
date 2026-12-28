import sys
from pathlib import Path
base = Path(sys.argv[0]).resolve().parent
sys.path.insert(0, str(base))
from run_tat import main
main()
