"""Primary-executor observation carries on the pinned LiteRT and LiteRT-LM sources."""
import hashlib
from pathlib import Path

from litert_source_pins import LITERT_REF
from source_patch_utils import active_source_carries, apply_source_patch

LM_PATCH = "native/bridge/npu_placement_lm_v020.patch"
LITERT_PATCH = "native/bridge/npu_placement_litert_v020.patch"
LM_SOURCES = {
    "runtime/conversation/BUILD": (
        "ca6f5ac98e8221b4c807daabbbdea04979bf9ed0ce2a03c34d8a97b79d2d6a4c",
        "046729491a7cab55e260890b2e6ab419a36b1319fff2088a0e8c53734d284df4",
    ),
    "runtime/conversation/conversation.cc": (
        "ffe1180fbc4147b84708695e8cbd39ff63c69edd76531449b448a08a217e99d5",
        "86d9402f88f2a12f85cd74582154653b3c30a8af142bc5b2e352a484af169483",
    ),
    "runtime/executor/BUILD": (
        "ce83f62f3b8c1547bb1959121ede7995e1898ff5d288d7ecaf120dffa139f296",
        "062ef7798fdbd81873a4e01a59953019a59435ffd6f332882de78a9bff2bdbab",
    ),
    "runtime/executor/llm_litert_compiled_model_executor.cc": (
        "4ccb5ef331ab7d10927d618fee8041cf030500700646efeb2aab0e57c3212c32",
        "eb2954454361439c9c80238fcde11500548f3c2ea5698d591b49b21106156be2",
    ),
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc": (
        "080f3e4121f0fbed33b1f9685fa1bd615d5cd0378d67f5a7e83e2eb4f0c1df7f",
        "76a1c5da1d3a64828d55ccc24e6243980e3414b3c515cedbe0f64f9413a78eb5",
    ),
    "runtime/framework/resource_management/BUILD": (
        "deb0674596fa62c008f48b66c3f13ae24f7e51a01d42d90d7f3c6024c4604d08",
        "ebb8b8c230c5db5e6941f4d7bbaaa0e5a2534062df20046081cbfde531c7e8ab",
    ),
    "runtime/framework/resource_management/serial_execution_manager.cc": (
        "cbc61a47697eee6618f5961c898c68fa4100f678ae39a583353642dc36e8bd4a",
        "8f4f07421b8d37f91f41a5a1d5af233656d7d711571447bb9d892464663d4495",
    ),
    "runtime/framework/resource_management/threaded_execution_manager.cc": (
        "38379da1009cdee5d69efbd7ed30df0a7e531cb7ac988f069841e965b70c5e60",
        "f43765ff6b15814ff158e8e50c3f15d1aab4ce0167fe87b5b4207b6d147da46b",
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
