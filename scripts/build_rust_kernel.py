"""Build the canonical Rust combat kernel (`kernel/`) and stage its shared library."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "kernel" / "Cargo.toml"
OUT_DIR = ROOT / "src" / "calculator"


def _lib_filename() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return "liblcc_kernel.dylib"
    if sys_name == "Windows":
        return "lcc_kernel.dll"
    return "liblcc_kernel.so"


def build() -> Path:
    cargo = shutil.which("cargo")
    if cargo is None:
        raise RuntimeError("cargo not found on PATH; install Rust to build kernel/")
    subprocess.run([cargo, "build", "--release", "--manifest-path", str(MANIFEST)], check=True)
    name = _lib_filename()
    built = ROOT / "kernel" / "target" / "release" / name
    dest = OUT_DIR / name
    shutil.copy2(built, dest)
    return dest


if __name__ == "__main__":
    out = build()
    print(f"Built {out}")
