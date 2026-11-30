"""Compile src/calculator/_fast_kernel.c into a native CPython extension."""

from __future__ import annotations

import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "calculator" / "_fast_kernel.c"
EXT = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
OUT = ROOT / "src" / "calculator" / f"_fast_kernel{EXT}"
INC = sysconfig.get_path("include")


def build() -> Path:
    cmd = ["gcc", "-O3", "-march=native", "-shared", "-fPIC", f"-I{INC}", str(SRC), "-o", str(OUT), "-lm"]
    subprocess.run(cmd, check=True)
    return OUT


if __name__ == "__main__":
    out = build()
    print(f"Built {out}")
