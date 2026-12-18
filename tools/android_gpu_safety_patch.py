"""Audited C API preflight patch for the exact Android Qwen3 safety policy."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/android_gpu_safety_v020.patch"
SOURCES = {
    "c/BUILD": (
        "c2d6ffa33af3f33675880809e1f22738f4876c2789e28a0b817362dc437aa235",
        "151e74043e7f47296001bff659380b9a2c0d63ecaa8232fb691bb47a52b35ec9",
    ),
    "c/engine.cc": (
        "3c6ad33671d109a8a5699ef1a857d54cada074583828659a6515506d0ba08d3c",
        "68334173c67f497484c51f42be3e28175895bd19b2015d2ef45313df673148b1",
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
