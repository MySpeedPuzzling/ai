"""The repository is public: nothing derived from players' data may be committed (docs/decisions.md D3).

Fails when git tracks a data or model file, or a file bigger than 1 MB. Synthetic fixtures live in
tests/fixtures/ and stay small and made up.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = {
    ".parquet",
    ".ndjson",
    ".gz",
    ".csv",
    ".npy",
    ".npz",
    ".pkl",
    ".joblib",
    ".safetensors",
    ".onnx",
    ".bin",
    ".pt",
    ".h5",
    ".sqlite",
    ".db",
    ".dump",
}


def _tracked() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.split("\0") if p]


def test_no_data_or_model_files_are_tracked():
    bad = [p.relative_to(ROOT) for p in _tracked() if p.suffix.lower() in FORBIDDEN and "fixtures" not in p.parts]
    assert bad == [], f"data or model files must never be committed: {bad}"


def test_no_big_files_are_tracked():
    big = [p.relative_to(ROOT) for p in _tracked() if p.is_file() and p.stat().st_size > 1_000_000]
    assert big == [], f"files over 1 MB: {big}"
