"""Identity of the Linux XNNPACK fresh cache carry."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_xnnpack_fresh_cache_v020.patch"
SOURCES = {
    "tflite/delegates/xnnpack/weight_cache.cc": (
        "95f6a194783f50ea79647ee7ed06ac7283fa948237554da3375fdd7e9cb78af7",
        "977edd7c83033a3fd4c4ced860f5add042a809f3fcddb6d75c5fda62ad1483cb",
    ),
    "tflite/delegates/xnnpack/weight_cache.h": (
        "9555b182e9ae786c3effcbdaad99100a15b0973fe8e162f89e1c60cfc5827b22",
        "6ad198b56faa65dae4be85806604984f5b040960f4aa68a9905b94962f9c7c82",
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
