"""Primary-executor observation carries on the pinned LiteRT and LiteRT-LM sources."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

LM_PATCH = "native/bridge/npu_placement_lm_v020.patch"
LITERT_PATCH = "native/bridge/npu_placement_litert_v020.patch"
LM_SOURCES = {
    "runtime/conversation/BUILD": (
        "8d16307ef657a19e7ea8b5296d9968ca7bcdea4a148f98930ebdae7f583e456d",
        "4190610313f0317a8e634d29ba06b43f1c637ff0229237e84aafab177d9de14f",
    ),
    "runtime/conversation/conversation.cc": (
        "bcd284bc4738df7c2e360e1f14ca734962a4688ee2ea79ba493ef820b68ec15e",
        "96ed672ec12b12df74ae5609b7b271f1cb9fc9e633ff6550ca1096a892c29a4c",
    ),
    "runtime/executor/BUILD": (
        "062badcf243706b668fa32f6043ad374ec89fa550fc2f3fa331308666d01a0c5",
        "cc83d6fb0dac295fcc9413ca51f5bfdefa4bcc9a9f1233b60167e452be90cb9b",
    ),
    "runtime/executor/llm_litert_compiled_model_executor.cc": (
        "4ccb5ef331ab7d10927d618fee8041cf030500700646efeb2aab0e57c3212c32",
        "eb2954454361439c9c80238fcde11500548f3c2ea5698d591b49b21106156be2",
    ),
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc": (
        "dea2ec7a0c6e2c03f37dfd424789b683bbfcf5c1eacfb16acfe80cd961479320",
        "02178cf49f2e4e82789d1124f72979ca4dcdf8bbb50d057f8c56f5d7d53515c4",
    ),
    "runtime/framework/resource_management/BUILD": (
        "cab3d9f02f01f98482b5eadd7d18437967f6c725128c71f5899ed61fc92260ed",
        "952509470a0d0e4a5dd7111dabbbe05ed5b565d831398a9cf47eb7f452e0cf03",
    ),
    "runtime/framework/resource_management/serial_execution_manager.cc": (
        "38c7f03e7542b8a9e416a6d5f8ed956ef23801e68251b60ef041d5153cabfede",
        "121748753597f3b672ce67b25fc7ae089dd8dfa9431adeb3a3d2fc1fc66830f9",
    ),
    "runtime/framework/resource_management/threaded_execution_manager.cc": (
        "01417ccec31d4fbd367d8c35ad4e8bfe17b595ec93889aa8ab659a9d9b0670ed",
        "9bdf17f9af0c200740a27db3093a139abe8ad880221c694c09948d4a11465a9d",
    ),
}
LITERT_SOURCES = {
    "litert/runtime/BUILD": (
        "87761eb7945954405028275535f2983e114a36b115ac5e96c6bea67060195d40",
        "14572f391269812c89cd67cb71e1d46c1f217e114142813a838dc78b96c7258a",
    ),
    "litert/runtime/compiled_model.cc": (
        "670eb1f5868c692da43dff35d094baa39545ef9a858f794a61c60156d78d025b",
        "4f53d337b8cb2ad7d1a47195ae96149d4d78fe3fbd26ad58bf55353095b7906a",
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
        (LITERT_PATCH, LITERT_SOURCES, "LiteRT@bf49eb62406d15948261a840c9dcd8e4f13b478c/"),
    ):
        sha = hashlib.sha256((Path(__file__).resolve().parents[1] / patch).read_bytes()).hexdigest()
        entries.extend({
            "id": "npu-placement-observation", "path": patch, "sha256": sha,
            "source": prefix + name, "preimageSha256Lf": pre, "postimageSha256Lf": post,
            "scope": "Android source-built runtimes; primary model and completed vendor dispatch",
        } for name, (pre, post) in sources.items())
    return entries
