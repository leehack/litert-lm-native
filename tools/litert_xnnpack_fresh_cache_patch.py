"""Identity of the Linux XNNPACK fresh cache carry."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_xnnpack_fresh_cache_v020.patch"
SOURCES = {
    "tflite/delegates/xnnpack/weight_cache.cc": (
        "5f238b538442da647631dcfcab88bb840e60f46d4246f6ac1c01f4154883b644",
        "b631d777e28428269bb0847fe6231d1b69224583dc4591c51e56c6c76a3db0b8",
    ),
    "tflite/delegates/xnnpack/weight_cache.h": (
        "d8cda8ddb2371d679c01debaa6db9e7ac2ea6642aca662c21d8960009e097e62",
        "6ab466fcb9afa7df93898f356d6476789bc4c9d9d6a47ba354f167f086396f20",
    ),
}


def fresh_cache_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "litert-xnnpack-fresh-cache",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"LiteRT@{LITERT_REF}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Linux source-built runtimes with a newly created path-owned XNNPACK cache",
    } for source, (preimage, postimage) in SOURCES.items()]
