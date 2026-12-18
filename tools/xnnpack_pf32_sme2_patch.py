"""Identity of the carried XNNPACK PF32 SME2 kernel rollback (#82)."""
import hashlib
import re
from pathlib import Path

from source_patch_utils import active_source_carries

PATCH_PATH = "native/bridge/xnnpack_pf32_sme2.patch"
# The PF32 SME2 kernels introduced here are nondeterministic with multiple
# threads (google/XNNPACK#11789).
REVERTED_COMMIT = "70a9c5e8acf90bef0c56f33a14529027585fd436"
TENSORFLOW_REF = "2b1a2b68725aa6363c5d6c31ab131eb489a9e124"
XNNPACK_COMMIT = "3d9b1d60035b59d6808abe82ca1ae5bfc05df5a0"
XNNPACK_SHA256 = "0624bd9f4546f9cceb6aea8bb90079dcac0a00cad2610725a68847aa5d907cec"
SOURCES = {
    "src/configs/gemm-config.c": (
        "3db269548d20e12249653bef09dec068147cf14e43b4ac558b7b02f4139263a0",
        "4d5eca5b3c85e0e9fabdcb65bf234857cb2303e20553f7196fb2394a158b1d95",
    ),
    "src/pf32-gemm/pf32-gemm-1x32-minmax-neonsme2.c": (
        "777115eb004977880b26ec4313d94a09f73157cbc44f3196585a1497411cbcc7",
        "5d9972ed94ad8382fa184ffd66709cccaf932aa2a20b91b419834ca45c04f7b8",
    ),
    "src/pf32-gemm/pf32-gemm-32x32-minmax-neonsme2.c": (
        "f101b386705e62f257c8c7e613474dd811d968316e968e2ff415fefe064f3abe",
        "aa692a7cfbfa6c88df6185caba1938502842d92219c9fe3e728cf1a08aa95301",
    ),
    "src/x32-pack-lh/x32-packlh-neonsme2.c": (
        "820b6c397d740e63efb03ab23be9a0c337b147a302dbce139ddcf55b7b8216f8",
        "5aa0176053653592a86ebc848261029f2494e23f9c9be25cc9923afc901345c0",
    ),
}


UPSTREAM_PATCHES = '    patches = ["@//third_party/xnnpack:windows_arm64.patch"],\n'
# Patches apply in order; the PQS8/QC4W opt-out (#84) edits the PF32 postimage
# of src/configs/gemm-config.c.
PATCHES = (
    "    patches = [\n"
    '        "@//third_party/xnnpack:windows_arm64.patch",\n'
    '        "@//bridge:xnnpack_pf32_sme2.patch",\n'
    '        "@//bridge:xnnpack_pqs8_qc4w_sme2.patch",\n'
    "    ],\n"
)


def archive(patches: str) -> str:
    # Upstream declares this archive ahead of tf_workspace2(): XLA's
    # tf_http_archive skips a repository that already exists, so this exact
    # archive is the one every target links.
    url = f"https://github.com/google/XNNPACK/archive/{XNNPACK_COMMIT}.zip"
    return f'''http_archive(
    name = "XNNPACK",
    patch_args = ["-p1"],
{patches}    sha256 = "{XNNPACK_SHA256}",
    strip_prefix = "XNNPACK-{XNNPACK_COMMIT}",
    urls = [
        "https://storage.googleapis.com/mirror.tensorflow.org/{url[8:]}",
        "{url}",
    ],
)
'''


UPSTREAM_ARCHIVE = archive(UPSTREAM_PATCHES)
ARCHIVE = archive(PATCHES)


def verify_tensorflow_pin(workspace: str) -> None:
    refs = re.findall(r'^TENSORFLOW_REF[ \t]*=[ \t]*(.*)$', workspace, re.MULTILINE)
    if refs != [f'"{TENSORFLOW_REF}"']:
        raise RuntimeError("TensorFlow pin changed; requalify the XNNPACK patches")


def verify_patched_xnnpack_archive(workspace: str, compatibility_tag: str) -> None:
    if not active_source_carries(compatibility_tag):
        raise RuntimeError(f"XNNPACK carries are unavailable for {compatibility_tag}; use its historical release ref")
    verify_tensorflow_pin(workspace)
    if (workspace.count(ARCHIVE) != 1
            or len(re.findall(r'^\s*name = "XNNPACK",$', workspace, re.MULTILINE)) != 1):
        raise RuntimeError("Unexpected XNNPACK archive in WORKSPACE; requalify the XNNPACK patches")


def declare_patched_xnnpack(workspace_text: str) -> str:
    """Appends the owner patches to the XNNPACK archive upstream declares."""
    verify_tensorflow_pin(workspace_text)
    if workspace_text.count(ARCHIVE) == 1:
        return workspace_text
    if (workspace_text.count(UPSTREAM_ARCHIVE) != 1
            or len(re.findall(r'^\s*name = "XNNPACK",$', workspace_text, re.MULTILINE)) != 1):
        raise RuntimeError("Unexpected XNNPACK archive in WORKSPACE; requalify the XNNPACK patches")
    return workspace_text.replace(UPSTREAM_ARCHIVE, ARCHIVE, 1)


def xnnpack_pf32_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "xnnpack-pf32-sme2",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"XNNPACK@{XNNPACK_COMMIT}/{source}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "source-built runtimes only; excludes official upstream prebuilts",
    } for source, (preimage, postimage) in SOURCES.items()]
