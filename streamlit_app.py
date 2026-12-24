from pathlib import Path
import runpy
import sys


ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))
runpy.run_path(str(ROOT_DIR / "src" / "dashboard.py"), run_name="__main__")
