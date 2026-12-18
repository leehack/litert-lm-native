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
        "2820421d945e95b77df59006e0addb982756fb360ad04ba2409218d78ccaf862",
        "7fa90296cfbeb1bcd2e3a8bf79c2f3b8cea485f8173a8d3c14d56c5132574ece",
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
        "68140051e0d3ec389e4f9b075927ffaa0ee3d2b3992349a198c379d85bab498e",
        "2a046e0431d50396b0dd38d1762317ee612d988976650cc7b720458f41a3d5c6",
    ),
    "litert/runtime/compiled_model.cc": (
        "7723bdd7bb3ff5e723848231a51085dfb7ebbd57bfb7e316b3d491d30f4881a5",
        "998216550a95532f123283896105fa46a7f303e572247388827b3d276de60889",
    ),
    "litert/runtime/compiled_model.h": (
        "aab1d28e05225854aedff760c8d36655d1018bd8e96bc19566ee5f1cbf563d2a",
        "ab0aad0502d357b89af9eba153bf853190ec0a41970ac99a4f9c268610b4e522",
    ),
    "litert/runtime/dispatch/BUILD": (
        "87e7ae6f547c725d1014fcb55d885c894b96d8bc9b88bc11ab3560800a0bbfb8",
        "44c25f9d48047880b2879ae56a8fbe2fe415a71ab2336ac66c391904920b8f04",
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
