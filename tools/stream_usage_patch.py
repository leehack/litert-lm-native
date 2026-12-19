"""Identity of the carried per-turn token usage patch (#91)."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries

BAZEL_DEFINE = "--define=litert_lm_usage_api=true"
PATCH_PATH = "native/bridge/stream_usage_v021.patch"
# Preimages are the stream finish-reason postimages where both patches apply.
SOURCES = {
    "c/c_api_internal.h": (
        "7476f0a86f33815a2e9ce0ebddf98aa42ce000056449b8fd63ec1f520600985c",
        "14d1a5090e12e6c2221f1fa4fb930ba1ae6e8c9663f6a67968087749203e1eda",
    ),
    "c/conversation.cc": (
        "aff7cb156ee6d811595e6263c7c7211ff976284134a0f4c05321cfdcaebd8d1e",
        "84aff99d9bd7b8071a7192d77acdcc99cbb1a6822d1662f45960e541965d4c59",
    ),
    "c/engine_internal.h": (
        "f0778651ee6dc3a2a1ff474e235ba3537f4c9aaa6f4c37e5a0d19fb1e8641030",
        "ab569b5c896f7b0c454e64fda1a73f89cea13ccb65e3ae0928e02df957d1baca",
    ),
    "runtime/conversation/BUILD": (
        "5d8d765245a8adad244191c8104d88e9867c687c892a3bc5d1fe9549f8639e23",
        "e4b12e28bf51ad029d6d9c4f542c6b6bd5a34276bbb8f9b0cfb829c8fc8f1f96",
    ),
    "runtime/conversation/conversation.cc": (
        "09348fbfac681ff0c94ff1ce35afabc5808c75b7786507f36c04220245946a97",
        "ca30bd2fed4b960290bf5f0c0abf917b60b9703d3d54b26b40caeb3d452957bc",
    ),
    "runtime/conversation/conversation.h": (
        "b40a35b4abb3ee7d9d2e495fbdbe12e39e2821a25e050d012e1e82ecc0a7aa21",
        "db104e24bc9ffdea1a0a567ca99506cdb94ac4ec9fe38d11b11a58caf996bdf8",
    ),
    "runtime/core/BUILD": (
        "3f8da4055347f14f6bd74121355f4e01c4f5ec88fdb1adc37e7b6cbe0dbc4623",
        "0eef15c1a1a2762ad63b364905e1f165d457ba6180a0234fb1e0bf7a038164c7",
    ),
    "runtime/core/tasks.cc": (
        "f9de78820c1820821d3e3810ff5a22676e28d25d99337a39dee1a3dbe5e71308",
        "c76b844d0f2b9ae9c618bfa72b3489a14e56a2909740f5f87bc5c530e59b5134",
    ),
    "runtime/framework/resource_management/BUILD": (
        "005075131a21d5849dc2f84171524619066872ec8606ba9184abe3e2baf45488",
        "b23cc3c78a8c3163855b7b84c51acbb846c4fd7a8bc13ef0f5749af308611e43",
    ),
    "runtime/framework/resource_management/serial_execution_manager.cc": (
        "dc2bd08d7781c289ac2c5166d0d76b084b8b92a485b25146a35ed84df58ee81a",
        "558fed761995955dd9120f6f3645d410bd7189ed04768b019db264cbdab17a3d",
    ),
    "runtime/framework/resource_management/threaded_execution_manager.cc": (
        "6a596e2bb2797e308beb0780462e9514f9493debbe3ff1208318b958fd47aea7",
        "2c969f4fb17d8de02e35b24bbe45e856bf532e24e5edfec4df71ba02f404768f",
    ),
}


def usage_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "stream-usage",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": source,
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "source-built runtimes only; excludes official upstream prebuilts",
    } for source, (preimage, postimage) in SOURCES.items()]
