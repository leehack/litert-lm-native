"""Identity of the carried stream finish-reason patch (#78)."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries

BAZEL_DEFINE = "--define=litert_lm_finish_reason_api=true"
PATCH_PATH = "native/bridge/stream_finish_reason_v020.patch"
SOURCES = {
    "c/c_api_internal.h": (
        "bcd6bce2a4b986f2cac4ba8869fef944cd3ee2fa47f21f837a1ff5c5876c1504",
        "546a4e509e368d2d0a3232df4f9c204d9c66beb9fe17fdca089e1ce5a545a777",
    ),
    "c/conversation.cc": (
        "518fe5457b36a020fe49b8370390ee47725afd083f457a7b92877fc55e98c246",
        "ef6ea2b8ec99fdc04704e93dff71ae1d125b2c3269268fd502eb87f6f7fb06e1",
    ),
    "c/engine_internal.h": (
        "7955c97b6f1c02a8a7828c370d7ec869dc1f1e23b3fa030b1d075e4a6a495af7",
        "e3663bc8be651228f40f6e23cd8ad088bb9975bf85dbc216abf55343157c1ff0",
    ),
    "runtime/conversation/conversation.cc": (
        "7e4e3ce8ddcb55acfa883c05fd78b9566beb9cd66396aa5bf74f7fce5eee680c",
        "fe59428d7105b5734bf432ed8694924f8cb936a338ce935058e64bcc878a53b9",
    ),
    "runtime/conversation/conversation.h": (
        "9473baf426606287e4d4170782d66fd2782b707e96a412b8d49e5586bf839f29",
        "1f4dfc4fb3d23d066dcf3c843326de66fa94bd18d81620f6abb956242669dcac",
    ),
    "runtime/core/tasks.cc": (
        "3970f6f747fc39e05746c3e80d4cadc315be28b01cf4911ed05aee7f40df10df",
        "38e068714f2995b86fb57121f2261369c471e1d5040a812f2531bacd96cb080a",
    ),
    "runtime/engine/io_types.h": (
        "99da02ec968a379099ca86e25ba5a0f91df820de1b58d9315c4c1215ac9474b3",
        "2c7c79d5a0f8d6de47fb8c3220de3b8b37230f9c49f8f4772f93dfa3b79f2a89",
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
