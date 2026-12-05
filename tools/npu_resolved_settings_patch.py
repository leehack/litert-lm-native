"""Resolved NPU executor settings carry (#136), applied after NPU observation."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/npu_resolved_settings_v0201.patch"
# Preimages are the NPU observation postimages where both patches apply.
SOURCES = {
    "runtime/executor/BUILD": (
        "062ef7798fdbd81873a4e01a59953019a59435ffd6f332882de78a9bff2bdbab",
        "8ccdcb9efd27e9bcb1d5021cb262e4f95a3d10c1583478757f6581d0bd31ff4e",
    ),
    "runtime/executor/llm_litert_compiled_model_executor_factory.cc": (
        "52f51e86737a3575281c50ae3c8bb1e1366677dc7109ace3c589a09cb81d891e",
        "f41d4d762fbff1a210762b23fec89cd7bdbce662f2e824d5128f0a23dc4d65a7",
    ),
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc": (
        "76a1c5da1d3a64828d55ccc24e6243980e3414b3c515cedbe0f64f9413a78eb5",
        "5532ae677edb5d5260a7f8a3e0c75cae0d824a508fb1ecf5a0da5c26502d8a43",
    ),
}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def apply(root: Path, tag: str) -> None:
    if not active_source_carries(tag):
        return
    observed = {name: _digest(root / name) for name in SOURCES}
    if all(observed[name] == post for name, (_, post) in SOURCES.items()):
        return
    if any(observed[name] != pre for name, (pre, _) in SOURCES.items()):
        raise RuntimeError("LiteRT-LM resolved NPU settings preimage mismatch")
    apply_source_patch(root, Path(__file__).resolve().parents[1] / PATCH_PATH)
    if any(_digest(root / name) != post for name, (_, post) in SOURCES.items()):
        raise RuntimeError("LiteRT-LM resolved NPU settings postimage mismatch")


def manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    sha = hashlib.sha256((Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()).hexdigest()
    return [{
        "id": "npu-resolved-settings", "path": PATCH_PATH, "sha256": sha,
        "source": name, "preimageSha256Lf": pre, "postimageSha256Lf": post,
        "scope": "Android source-built runtimes; NPU executor option resolution",
    } for name, (pre, post) in SOURCES.items()]
