"""Apply audited patches relative to the upstream source root."""

import hashlib
import os
import re
import subprocess
from pathlib import Path


def source_sha256(data: bytes) -> str:
    # git apply can emit CRLF under core.autocrlf=true on Windows.
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def apply_source_patch(
    source_root: Path, patch_file: Path, *, ignore_space_change: bool = False,
) -> None:
    # An enclosing owner repository can silently filter out Git-format hunks.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": source_root.resolve().parent.as_posix()}
    args = ["--ignore-space-change"] if ignore_space_change else []
    args.append(str(patch_file))
    subprocess.run(["git", "apply", "--check", *args], check=True, cwd=source_root, env=env)
    subprocess.run(["git", "apply", *args], check=True, cwd=source_root, env=env)


def active_source_carries(tag: str) -> bool:
    """Older release refs own their carries. A newer baseline requires requalification."""
    if tag == "v0.21.0":
        return True
    version = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    if version and tuple(map(int, version.groups())) < (0, 21, 0):
        return False
    raise RuntimeError(f"LiteRT-LM source carries have no explicit decision for {tag}")
