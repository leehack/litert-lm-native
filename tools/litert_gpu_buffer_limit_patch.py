"""Source identities for propagating GPU delegate resource failures (#187)."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries, apply_source_patch, source_sha256

PATCH_PATH = "native/bridge/litert_gpu_buffer_limit_v021.patch"
LM_PATCH_PATH = "native/bridge/litert_lm_gpu_resource_status_v021.patch"
LM_SOURCE = "c/error_reporter.cc"
LM_PREIMAGE = "9c4d0ef180c3e6c6ee10dd1d71b0e033929e485a4012a8aa54469f7fa5a5f9e6"
LM_POSTIMAGE = "a380493fc6df8dc482831231e6c082de8151f1c6d731c9919f5bc467fb450cc5"
SOURCES = {
    "litert/c/litert_compiled_model.cc": (
        "9e7446ae3c6e9f818746e1d73800a4f0fa2d188f490cc3a2bf42ce1f40cbe4e9",
        "36f13dad493fc3078ecac5823ad61221de820f9583c355ba55c414d55c3ec79c",
    ),
    "litert/cc/BUILD": (
        "b0b70be82973e73533064fa006276561c6959f3ac33847eef7e1de31d04eabda",
        "1d5dbbbbc07e12ce3ec86072bf7002fe3fa02ee402648d3167ad8eb8783a5b36",
    ),
    "litert/cc/litert_macros.h": (
        "8ef0b550fd0897efad126763c46a1e5c5afee41f741503a184a566d6b257468c",
        "9ed4ce25dcd87ac13fb371cfc00be0d4d6a4bd0201b0fed86c9d33e9579d773b",
    ),
    "ml_drift_delegate/delegate/delegate_kernel_litert.cc": (
        "bdd8edc3f9eb29595d66bc40e5635a21f675515281aa6aab2615dde646adc3fe",
        "e891257e82803afbb935a11ef537e45a24b968aff7bb4ed2b4755f69dc219857",
    ),
}


def apply_lm_patch(source_root: Path, compatibility_tag: str) -> None:
    if not active_source_carries(compatibility_tag):
        return
    source = source_root / LM_SOURCE
    digest = source_sha256(source.read_bytes())
    if digest == LM_POSTIMAGE:
        return
    if digest != LM_PREIMAGE:
        raise RuntimeError("LiteRT-LM GPU resource status preimage mismatch; requalify")
    apply_source_patch(source_root, Path(__file__).resolve().parents[1] / LM_PATCH_PATH)
    if source_sha256(source.read_bytes()) != LM_POSTIMAGE:
        raise RuntimeError("LiteRT-LM GPU resource status postimage mismatch; requalify")


def gpu_buffer_limit_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    records = []
    for patch, sources, prefix in (
        (PATCH_PATH, SOURCES, f"LiteRT@{LITERT_REF}/"),
        (LM_PATCH_PATH, {LM_SOURCE: (LM_PREIMAGE, LM_POSTIMAGE)}, ""),
    ):
        sha = hashlib.sha256((Path(__file__).resolve().parents[1] / patch).read_bytes()).hexdigest()
        records.extend({
            "id": "litert-gpu-buffer-limit-status",
            "path": patch,
            "sha256": sha,
            "source": prefix + source,
            "preimageSha256Lf": preimage,
            "postimageSha256Lf": postimage,
            "scope": "Source-built runtimes with the in-process LiteRT GPU delegate",
        } for source, (preimage, postimage) in sources.items())
    return records
