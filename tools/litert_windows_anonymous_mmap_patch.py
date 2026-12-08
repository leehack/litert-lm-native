"""Identity of the Windows ML Drift anonymous file mapping carry."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_windows_anonymous_mmap_v0201.patch"
SOURCES = {
    "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc": (
        "7bb0fff8a448802c0571b166b0412719be2593a8451940305cd8c43d3c87bbbf",
        "3cf825a59ea3710c04ed3ee23dcd9fd8c9afeebc5e6dc32a64d2dedc593265b1",
    ),
}


def windows_anonymous_mmap_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "litert-windows-anonymous-mmap",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"LiteRT@{LITERT_REF}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Windows source-built runtimes with an ML Drift weight cache",
    } for source, (preimage, postimage) in SOURCES.items()]
