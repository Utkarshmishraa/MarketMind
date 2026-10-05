import sys
from pathlib import Path

MIA = Path(__file__).resolve().parents[2]
if str(MIA) not in sys.path:
    sys.path.insert(0, str(MIA))
