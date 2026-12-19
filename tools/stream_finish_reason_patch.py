"""Identity of the carried stream finish-reason patch (#78)."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries

BAZEL_DEFINE = "--define=litert_lm_finish_reason_api=true"
PATCH_PATH = "native/bridge/stream_finish_reason_v021.patch"
SOURCES = {
    "c/c_api_internal.h": (
        "20de74cd86e40224e4ca2d3628d5e728e52dc171c2224bc67c14580eedb7f2df",
        "7476f0a86f33815a2e9ce0ebddf98aa42ce000056449b8fd63ec1f520600985c",
    ),
    "c/conversation.cc": (
        "1c577da7f0838aaa47fa676ed1bb8968e190a7e9bf97a7e0980cb74a0c57a436",
        "aff7cb156ee6d811595e6263c7c7211ff976284134a0f4c05321cfdcaebd8d1e",
    ),
    "c/engine_internal.h": (
        "a76b71ff9fdf95ca989e14900f083e3bf421661483e9312bf1e54f2130d59224",
        "f0778651ee6dc3a2a1ff474e235ba3537f4c9aaa6f4c37e5a0d19fb1e8641030",
    ),
    "runtime/conversation/conversation.cc": (
        "cb208e241fedb610aa3b46660e635a1dacf5ce1b469d9969a006b240687473ec",
        "09348fbfac681ff0c94ff1ce35afabc5808c75b7786507f36c04220245946a97",
    ),
    "runtime/conversation/conversation.h": (
        "dab5341612fee7340c1f4bba81fd8f59bd66249f916286cec8977d93cb413e16",
        "b40a35b4abb3ee7d9d2e495fbdbe12e39e2821a25e050d012e1e82ecc0a7aa21",
    ),
    "runtime/core/tasks.cc": (
        "316e674b589d8937b3b96e4606070b9cd2b8ed3223506b704126947e2af58078",
        "f9de78820c1820821d3e3810ff5a22676e28d25d99337a39dee1a3dbe5e71308",
    ),
    "runtime/engine/io_types.h": (
        "8e0134a86094804dd2ecf842f3096a60fade51cfbbf5e1e05b4a563f44d49abb",
        "0144ba328c2cb1ca364d6555940e961c3b654ffea2b7361dbd9f7277abfbfa64",
    ),
}


def finish_reason_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_path = PATCH_PATH
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / patch_path).read_bytes()
    ).hexdigest()
    return [{
        "id": "stream-finish-reason",
        "path": patch_path,
        "sha256": patch_sha256,
        "source": source,
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "source-built runtimes only; excludes official upstream prebuilts",
    } for source, (preimage, postimage) in SOURCES.items()]
