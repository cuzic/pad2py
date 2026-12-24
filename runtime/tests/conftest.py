import sys
from pathlib import Path

# 入れずに(`uv add` せずに)リポジトリの src の部品を試す
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
