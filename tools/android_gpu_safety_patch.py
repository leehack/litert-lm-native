"""Audited C API preflight patch for the exact Android Qwen3 safety policy."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/android_gpu_safety_v020.patch"
SOURCES = {
    "c/BUILD": (
        "cdd78f10cbc226bd45602f868dc07ae44bb9ed9ca1c9bf1c965fa9d47c6b34fe",
        "78699dba1264eb02210c370d5741bcc8ab949cc368e3a3176be32a8feba41efb",
    ),
    "c/engine.cc": (
        "7c74271da0c80577c3c5da42292d767b46b6397cf84a46d0ec57fe2a6f7bf736",
        "5943f85e0effe76ceb6d3319ac98c6d6bec357ad305253f0eb2df19441330965",
    ),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def apply(source_root: Path, tag: str) -> None:
    if not active_source_carries(tag):
        return
    observed = {name: digest(source_root / name) for name in SOURCES}
    if all(observed[name] == post for name, (_, post) in SOURCES.items()):
        return
    if any(observed[name] != pre for name, (pre, _) in SOURCES.items()):
        raise RuntimeError("C API safety source changed; requalify Android GPU preflight")
    patch = Path(__file__).resolve().parents[1] / PATCH_PATH
    apply_source_patch(source_root, patch)
    if any(digest(source_root / name) != post for name, (_, post) in SOURCES.items()):
        raise RuntimeError("Android GPU preflight postimage mismatch")


def manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    sha = hashlib.sha256((Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()).hexdigest()
    return [{"id": "android-qwen3-gpu-safety", "path": PATCH_PATH, "sha256": sha,
             "source": name, "preimageSha256Lf": pre, "postimageSha256Lf": post,
             "scope": "source-built runtimes only; Android C API guard; excludes official upstream prebuilts"}
            for name, (pre, post) in SOURCES.items()]
