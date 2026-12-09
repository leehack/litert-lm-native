"""Identity of the Windows ML Drift file-mapping handle carry."""

import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from litert_windows_anonymous_mmap_patch import SOURCES as ANONYMOUS_MMAP_SOURCES
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_windows_mmap_handle_v0201.patch"
SOURCE = "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc"
SOURCES = {
    SOURCE: (
        ANONYMOUS_MMAP_SOURCES[SOURCE][1],
        "db88eb438a705e4b734ed78ee4539b7231a7a91ee05deeeb86a18a7b3e880a85",
    ),
}


def windows_mmap_handle_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "litert-windows-mmap-handle",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"LiteRT@{LITERT_REF}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Windows source-built runtimes with an ML Drift weight cache",
    } for source, (preimage, postimage) in SOURCES.items()]
