import sys
from pathlib import Path

# app/main.py を import できるようにする
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
