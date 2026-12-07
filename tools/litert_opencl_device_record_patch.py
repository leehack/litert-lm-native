"""Identity of the Android OpenCL device record carry (llamadart#2864)."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_opencl_device_record_v0201.patch"
FORMAT = b"OpenCL device: name=%s, vendor=%s, type=%s"
SOURCES = {
    "litert/runtime/gpu_environment.cc": (
        "1224996fb7ca48dd8070d65141522fd53f048acc8a01bfe026c5e5da5e933dbe",
        "861540a683afdc7af8f8b27ce3e12be9a7fb12b3713331a4babd37bba56b035f",
    ),
}


def opencl_device_record_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "litert-opencl-device-record",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"LiteRT@{LITERT_REF}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Android source-built runtimes; one runtime log record naming the OpenCL device LiteRT creates",
    } for source, (preimage, postimage) in SOURCES.items()]
