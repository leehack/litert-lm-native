"""Primary-executor observation carries on the pinned LiteRT and LiteRT-LM sources."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries, apply_source_patch

LM_PATCH = "native/bridge/npu_placement_lm_v021.patch"
LITERT_PATCH = "native/bridge/npu_placement_litert_v020.patch"
LM_SOURCES = {
    "runtime/conversation/BUILD": (
        "e4b12e28bf51ad029d6d9c4f542c6b6bd5a34276bbb8f9b0cfb829c8fc8f1f96",
        "81be6e9fee280aa07a03c8133e5ce98d27b8517e0be2662eeaa10d753e9bfe35",
    ),
    "runtime/conversation/conversation.cc": (
        "ca30bd2fed4b960290bf5f0c0abf917b60b9703d3d54b26b40caeb3d452957bc",
        "3b4501671414239c0e4018cdd5120e9e5b3f8845295a631236e726bd0a1d5a84",
    ),
    "runtime/executor/BUILD": (
        "d7cf554879e31e5952a923aa28762c164be4998149b21b8027b59b6d619667dd",
        "ab12415a41fda0851b316205aeaf75e27dbf044e09bfae0db9ce7d664aa09449",
    ),
    "runtime/executor/llm_litert_compiled_model_executor.cc": (
        "5d1ba4482ea92c5d374c32255c0f25713ed134a7e3f585efad4b553b28188e22",
        "58ec4b68bf6dd442e7ab096e107aab08671dd826f8c60aebd41fb78c5e445451",
    ),
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc": (
        "e3323f660c52e15fab7c897d139f8ddf317c87536e26d911edc8c3fffabad0c5",
        "7b2ff5b773c34a2e14e5a72af338f451cba169e66c6649559db98ef21326d32e",
    ),
    "runtime/framework/resource_management/BUILD": (
        "b23cc3c78a8c3163855b7b84c51acbb846c4fd7a8bc13ef0f5749af308611e43",
        "0f2baea5784f6c1f2cf6f9130c3f4c1778a43d42a4a99c0deb66b60c752e9c55",
    ),
    "runtime/framework/resource_management/serial_execution_manager.cc": (
        "558fed761995955dd9120f6f3645d410bd7189ed04768b019db264cbdab17a3d",
        "479171a4176e94bdedc5f591945963f7e27614b8bed10d23512366e10debb6ba",
    ),
    "runtime/framework/resource_management/threaded_execution_manager.cc": (
        "2c969f4fb17d8de02e35b24bbe45e856bf532e24e5edfec4df71ba02f404768f",
        "3bb28964327d27cc17afa154dd1a41483b8b53f087042fae1dbefbf28cb9764e",
    ),
}
LITERT_SOURCES = {
    "litert/runtime/BUILD": (
        "60683e9652f57a90a6d890e44758218a78467824c486298c840436ea8e7dcae3",
        "0aac0b6b63b49490210b40a2c9356d359e154137358ccd547a2017dc48e53aa3",
    ),
    "litert/runtime/compiled_model.cc": (
        "03e700c140c1a136ee2e77d73e7daa22e832cc43d26bed0b2f2dbd6ab5c52c09",
        "51271afe6ca282d9a3e319f18698d5ccc36941ffed2ea45bf66cdc76a852e496",
    ),
    "litert/runtime/compiled_model.h": (
        "e75503dd12b87cb548af655201d22b0d1034d608baba3d1f2e54bb1713a2d4b9",
        "ffb2574e05ae23d603cac6eb290c6b75562f152615ce48e281ae48cded493106",
    ),
    "litert/runtime/dispatch/BUILD": (
        "108286ebfced0a675f1fa5e6b7bad120c07e8dc81c1e14b56c6029f5e3ad7b98",
        "843c2abfb829ab9522ca597864ffb511f17d6cd62e241f4a1365e3a5f02d4374",
    ),
    "litert/runtime/dispatch/dispatch_delegate_kernel.cc": (
        "6c5530c0ce6a96deaa27d39b28db1dbaf709ea224d305a116c9e12f6308775d2",
        "d5d6183b16fa5bce7c5bb3937cf58ced62d04d917cd4054827f240ebd697c5f4",
    ),
    "litert/runtime/dispatch/litert_dispatch.cc": (
        "923dc3665ead4c99c9c4b7a5d48eedfc4084a63ffb1fdcdbbf5cb13bb7de873a",
        "36a03a87ea00ddca08a66db176646d66e51b271a952b7c270d386f5ea50c278e",
    ),
}

def apply(root: Path, tag: str) -> None:
    if not active_source_carries(tag):
        return

    def matches(index: int) -> bool:
        return all(hashlib.sha256((root / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                   == hashes[index] for name, hashes in LM_SOURCES.items())

    if matches(1):
        return
    if not matches(0):
        raise RuntimeError("LiteRT-LM NPU observation preimage mismatch")
    apply_source_patch(root, Path(__file__).resolve().parents[1] / LM_PATCH)
    if not matches(1):
        raise RuntimeError("LiteRT-LM NPU observation postimage mismatch")


def manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    entries = []
    for patch, sources, prefix in (
        (LM_PATCH, LM_SOURCES, ""),
        (LITERT_PATCH, LITERT_SOURCES, f"LiteRT@{LITERT_REF}/"),
    ):
        sha = hashlib.sha256((Path(__file__).resolve().parents[1] / patch).read_bytes()).hexdigest()
        entries.extend({
            "id": "npu-placement-observation", "path": patch, "sha256": sha,
            "source": prefix + name, "preimageSha256Lf": pre, "postimageSha256Lf": post,
            "scope": "Android source-built runtimes; primary model and completed vendor dispatch",
        } for name, (pre, post) in sources.items())
    return entries
