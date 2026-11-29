"""Downloads the pinned Maia-3 ONNX model and checks its SHA-256.

Usage: python -I scripts/fetch_model.py [dest_dir]   (default ~/.cache/move-engine)
Prints the model path. Idempotent: an existing file with the right hash is kept.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

REVISION = "923df9a2e9396b54a09b168bb858ebbd5e5b76bc"
NAME = "maia3-5m.fp32.onnx"
URL = f"https://huggingface.co/bqrio/maia3-onnx/resolve/{REVISION}/{NAME}"
SIZE = 20_968_519
SHA256 = "02944645ab2454f628aa814887e5d4bdcd1b4f58b1aed6cfdbd1bbfbc55b7e4a"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / NAME
    if path.exists() and path.stat().st_size == SIZE and sha256(path) == SHA256:
        return path
    tmp = path.with_suffix(".part")
    urllib.request.urlretrieve(URL, tmp)
    if tmp.stat().st_size != SIZE or sha256(tmp) != SHA256:
        tmp.unlink()
        raise SystemExit(f"{NAME}: size or SHA-256 mismatch")
    tmp.replace(path)
    return path


if __name__ == "__main__":
    print(fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".cache" / "move-engine"))
