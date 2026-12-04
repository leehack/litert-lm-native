"""Identity of the carried per-turn token usage patch (#91)."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries

BAZEL_DEFINE = "--define=litert_lm_usage_api=true"
PATCH_PATH = "native/bridge/stream_usage_v0201.patch"
# Preimages are the stream finish-reason postimages where both patches apply.
SOURCES = {
    "c/c_api_internal.h": (
        "546a4e509e368d2d0a3232df4f9c204d9c66beb9fe17fdca089e1ce5a545a777",
        "fe839282b929472b281171a944cbde11135da92bc79f27e811ce0b37b95f24e6",
    ),
    "c/conversation.cc": (
        "ef6ea2b8ec99fdc04704e93dff71ae1d125b2c3269268fd502eb87f6f7fb06e1",
        "9a27e4f8110d67716fe7be261d1e2c10baaa8ac899d7a84a31071846fb9b6104",
    ),
    "c/engine_internal.h": (
        "e3663bc8be651228f40f6e23cd8ad088bb9975bf85dbc216abf55343157c1ff0",
        "1cc54704f836129d9bcd9b1d93b2daa6119c155fe5a84c4ac8467460e7a75402",
    ),
    "runtime/conversation/BUILD": (
        "8d16307ef657a19e7ea8b5296d9968ca7bcdea4a148f98930ebdae7f583e456d",
        "ca6f5ac98e8221b4c807daabbbdea04979bf9ed0ce2a03c34d8a97b79d2d6a4c",
    ),
    "runtime/conversation/conversation.cc": (
        "fe59428d7105b5734bf432ed8694924f8cb936a338ce935058e64bcc878a53b9",
        "ffe1180fbc4147b84708695e8cbd39ff63c69edd76531449b448a08a217e99d5",
    ),
    "runtime/conversation/conversation.h": (
        "1f4dfc4fb3d23d066dcf3c843326de66fa94bd18d81620f6abb956242669dcac",
        "a0b6ed54161022b010e8c50bb79a7be78c9fd0325bc0b7c1331bdd872c1b93e9",
    ),
    "runtime/core/BUILD": (
        "26323319fa76268aa688fca90b2cde77d8ed30a49956bbb79331acc0fb5bcead",
        "0ab08e4ba209128e1d8640ee535d4e6dc5c3a9e2553f8c9a46186d5edc1db346",
    ),
    "runtime/core/tasks.cc": (
        "38e068714f2995b86fb57121f2261369c471e1d5040a812f2531bacd96cb080a",
        "4b1c52ae111c5f709ed84665fbe0901fbc97557ce85dabe7a5a6623a33e923b9",
    ),
    "runtime/framework/resource_management/BUILD": (
        "cab3d9f02f01f98482b5eadd7d18437967f6c725128c71f5899ed61fc92260ed",
        "deb0674596fa62c008f48b66c3f13ae24f7e51a01d42d90d7f3c6024c4604d08",
    ),
    "runtime/framework/resource_management/serial_execution_manager.cc": (
        "38c7f03e7542b8a9e416a6d5f8ed956ef23801e68251b60ef041d5153cabfede",
        "cbc61a47697eee6618f5961c898c68fa4100f678ae39a583353642dc36e8bd4a",
    ),
    "runtime/framework/resource_management/threaded_execution_manager.cc": (
        "01417ccec31d4fbd367d8c35ad4e8bfe17b595ec93889aa8ab659a9d9b0670ed",
        "38379da1009cdee5d69efbd7ed30df0a7e531cb7ac988f069841e965b70c5e60",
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
