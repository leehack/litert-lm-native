"""Identity and fail-closed application of the HF ByteLevel grammar fix (#100)."""
import hashlib
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/huggingface_token_bytes_v020.patch"
SOURCES = {
    "runtime/components/constrained_decoding/BUILD": (
        "d7f39d0c85dd401b585d23e596a139999850507827a8fcc751048028f82bb522",
        "90c3ba535c27aa79fa6ecb58b3955d52851fb65950922d04ae8aac55efc28a29",
    ),
    "runtime/components/constrained_decoding/llg_constraint_provider.cc": (
        "5cf44da27af4fda504748e8cd0693b265f3fe437230e9919f737b6a93509e8e7",
        "1472d61e281b68edce477a1fc2628959961548284e730d7fe407415f1b2d38f8",
    ),
    "support/tokenizer/BUILD": (
        "8d7f0fb096e24f468057dd4a4d276962e898693857dedb0743805be388117610",
        "117ab89ab377a2067b34f8ea84a9fdc2d054d0b3303a49c85f24ff3542660c01",
    ),
    "support/tokenizer/huggingface_tokenizer.cc": (
        "a009cbb8b99d28bdbfaf46b3b36fbeb165789a2b382c5f2d2c7026a2c7fd99db",
        "57bea0c19e669b058d222ee0b0721fb8842809e5295eee90a84cc9ac8b01567d",
    ),
    "support/tokenizer/huggingface_tokenizer.h": (
        "e50382dea206a9cda6a342f021179a93995d7efa1796931068d7094388647bf2",
        "b207230ebb4beb3a526d3451478b3df3824e25bfb5d8be1c493c9525f6254fce",
    ),
    "support/tokenizer/tokenizer.h": (
        "0fc03ac1ced4d33dfbcb68937d8d72eb0061fba9baafdbca87aeed85f3e6611a",
        "c175acb7e8b655b7b30dcc34d66a0165625a406821900dc47d34a3a200aa9e15",
    ),
}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def apply(source_root: Path, tag: str) -> None:
    if not active_source_carries(tag):
        return
    sources = SOURCES
    digests = {name: _digest(source_root / name) for name in sources}
    if all(digests[name] == post for name, (_, post) in sources.items()):
        return
    if any(digests[name] != pre for name, (pre, _) in sources.items()):
        raise RuntimeError("Tokenizer or grammar source changed; requalify #100 token bytes patch")
    patch = Path(__file__).resolve().parents[1] / PATCH_PATH
    apply_source_patch(source_root, patch, ignore_space_change=True)
    mismatches = [name for name, (_, post) in sources.items()
                  if _digest(source_root / name) != post]
    if mismatches:
        raise RuntimeError(
            f"HuggingFace token bytes postimage mismatch for {', '.join(mismatches)}; "
            "requalify #100")


def token_bytes_patch_manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    digest = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()).hexdigest()
    return [{
        "id": "huggingface-token-bytes", "path": PATCH_PATH, "sha256": digest,
        "source": name, "preimageSha256Lf": pre, "postimageSha256Lf": post,
        "scope": "source-built runtimes only; excludes official upstream prebuilts",
    } for name, (pre, post) in SOURCES.items()]
