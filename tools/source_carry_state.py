"""Whole-tree state of the in-tree LiteRT-LM source carries."""

from pathlib import Path

from asr_overlap_patch import source_patch_manifest, source_sha256
from source_patch_utils import active_source_carries


def source_carry_order(platform: str) -> tuple[str, ...]:
    """Carry IDs in the order build_runtime applies them."""
    android = platform == "android"
    return (
        *(("android-automatic-gpu",) if android else ()),
        "asr-untimed-overlap",
        "stream-finish-reason",
        "stream-usage",
        *(("npu-placement-observation", "npu-resolved-settings") if android else ()),
        "huggingface-token-bytes",
        "android-qwen3-gpu-safety",
        # The Windows carry uses the GPU safety postimage of c/engine.cc.
        *(("windows-engine-fd",) if platform == "windows" else ()),
    )


def in_tree_carries(tag: str) -> list[dict]:
    # External repositories use "Repo@ref/path" in the inventory.
    return [entry for entry in source_patch_manifest(tag) if "@" not in entry["source"]]


def expected_source_digests(platform: str, tag: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return stock and prepared digests for all carry-touched paths."""
    entries = in_tree_carries(tag)
    stock: dict[str, str] = {}
    for path in sorted({entry["source"] for entry in entries}):
        touching = [entry for entry in entries if entry["source"] == path]
        preimages = {entry["preimageSha256Lf"] for entry in touching}
        postimages = {entry["postimageSha256Lf"] for entry in touching}
        roots = preimages - postimages
        if len(roots) != 1:
            raise RuntimeError(f"Source carry inventory has no single stock digest for {path}")
        stock[path] = roots.pop()

    prepared = stock.copy()
    for carry in source_carry_order(platform):
        touched = [entry for entry in entries if entry["id"] == carry]
        if not touched:
            raise RuntimeError(f"Source carry {carry} is missing from the inventory")
        for entry in touched:
            path = entry["source"]
            if prepared[path] != entry["preimageSha256Lf"]:
                raise RuntimeError(f"Source carry {carry} does not follow the inventory for {path}")
            prepared[path] = entry["postimageSha256Lf"]
    return stock, prepared


def source_carries_prepared(
    source_root: Path, platform: str, tag: str, *, required: bool = False,
) -> bool:
    """Check the final carry state, leaving unrecognized stock drift to the appliers."""
    if not active_source_carries(tag):
        return False
    stock, prepared = expected_source_digests(platform, tag)
    applied: dict[str, set[str]] = {path: set() for path in stock}
    for entry in in_tree_carries(tag):
        applied[entry["source"]].add(entry["postimageSha256Lf"])

    observed = {}
    for path in stock:
        source = source_root / path
        observed[path] = source_sha256(source.read_bytes()) if source.is_file() else None
    mismatched = [path for path in stock if observed[path] != prepared[path]]
    if not mismatched:
        return True

    listed = ", ".join(mismatched[:4])
    if len(mismatched) > 4:
        listed += f" and {len(mismatched) - 4} more"
    if required:
        raise RuntimeError(f"Source carries left {listed} off the audited {platform} postimage; requalify")
    if any(observed[path] in applied[path] for path in stock):
        raise RuntimeError(
            f"Source tree is partially patched or patched for another platform, not {platform} "
            f"({listed}); use a fresh --source-root"
        )
    return False
