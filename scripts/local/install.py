"""Install a separate MLX runtime and pinned weights for the Focus provider."""

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = Path.home() / "Library/Application Support/Freefall Focus/inference"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def install():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SystemExit("Local inference requires Apple silicon.")
    dest = ROOT / "qwen3-vl-4b"
    dest.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((HERE / "weights.json").read_text())
    for name, digest in manifest["files"].items():
        target = dest / name
        if target.is_file() and sha(target) == digest:
            continue
        print(f"Fetching {name}", flush=True)
        url = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}/{name}"
        with NamedTemporaryFile(dir=dest, delete=False) as temp:
            path = Path(temp.name)
            try:
                with urlopen(url, timeout=90) as response:
                    while data := response.read(1024 * 1024):
                        temp.write(data)
                temp.flush()
                if sha(path) != digest:
                    raise ValueError(f"Unexpected checksum for {name}")
                path.replace(target)
            finally:
                path.unlink(missing_ok=True)
    venv = ROOT / "venv"
    if not (venv / "bin/python").exists():
        subprocess.run(["uv", "venv", "--python", "3.12", str(venv)], check=True)
    subprocess.run(
        ["uv", "pip", "sync", "--python", str(venv / "bin/python"), str(HERE / "requirements.txt")], check=True
    )
    subprocess.run([sys.executable, "-m", "freefall.cli", "speech-model", "install", "parakeet:v3"], check=True)
    (ROOT / "ready").write_text(manifest["revision"] + "\n")
    print("Local models ready. Choose Qwen MLX in Freefall Focus.")


if __name__ == "__main__":
    install()
