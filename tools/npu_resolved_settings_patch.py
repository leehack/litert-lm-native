"""Resolved NPU executor settings carry (#136), applied after NPU observation."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/npu_resolved_settings_v021.patch"
# Preimages are the NPU observation postimages where both patches apply.
SOURCES = {
    "runtime/executor/BUILD": (
        "ab12415a41fda0851b316205aeaf75e27dbf044e09bfae0db9ce7d664aa09449",
        "f13b06f1a912c4403ec32cd30034a55ea30861c9d0bce6d27435edadc411c1bc",
    ),
    "runtime/executor/llm_litert_compiled_model_executor_factory.cc": (
        "52f51e86737a3575281c50ae3c8bb1e1366677dc7109ace3c589a09cb81d891e",
        "f41d4d762fbff1a210762b23fec89cd7bdbce662f2e824d5128f0a23dc4d65a7",
    ),
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc": (
        "7b2ff5b773c34a2e14e5a72af338f451cba169e66c6649559db98ef21326d32e",
        "47e28442299415632969bd634bdb19562c35068509460f4ef893e922bdf9d538",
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
