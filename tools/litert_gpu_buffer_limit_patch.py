"""Identity of the LiteRT GPU buffer-limit status carry (#187)."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/litert_gpu_buffer_limit_v021.patch"
SOURCES = {
    "litert/c/litert_compiled_model.cc": (
        "9e7446ae3c6e9f818746e1d73800a4f0fa2d188f490cc3a2bf42ce1f40cbe4e9",
        "8e77da915b9daeb99092e7b0b149e0c55cf069676709c2402e0f2959acabe972",
    ),
    "litert/cc/litert_macros.h": (
        "8ef0b550fd0897efad126763c46a1e5c5afee41f741503a184a566d6b257468c",
        "0bdecb58705fc5e92789918f163fb85813aa776d6ed87c5439df6cc086c8f472",
    ),
    "ml_drift_delegate/delegate/delegate_kernel_litert.cc": (
        "bdd8edc3f9eb29595d66bc40e5635a21f675515281aa6aab2615dde646adc3fe",
        "dfbf64f9fdb8b23764e6e3196aa335825e36b7c5b35c083993bd3fa656c9a250",
    ),
}


def gpu_buffer_limit_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "litert-gpu-buffer-limit-status",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"LiteRT@{LITERT_REF}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Source-built runtimes with the in-process LiteRT GPU delegate",
    } for source, (preimage, postimage) in SOURCES.items()]
