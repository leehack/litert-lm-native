"""Run TensorFlow's repository-rule patch_cmds with the configured shell."""

import json

UPSTREAM_ARCHIVE = '''http_archive(
    name = "org_tensorflow",
    patches = ["@//third_party/tensorflow:tensorflow.patch"],
    sha256 = TENSORFLOW_SHA256,
'''
# Windows resolves a bare "bash" to the WSL launcher, which has no distribution
# on CI runners. Native http_archive already uses BAZEL_SH.
PATCH_COMMAND = (
    """awk -v 'before=            res = ctx.execute(["bash", "-c", cmd])' """
    """-v 'after=            res = ctx.execute([ctx.os.environ.get("BAZEL_SH", "bash"), "-c", cmd])' """
    """'$0 == before { $0 = after; matches++ } { print } END { exit(matches != 1) }' """
    "third_party/repo.bzl > third_party/repo.bzl.tmp "
    "&& mv third_party/repo.bzl.tmp third_party/repo.bzl "
    "|| { echo 'Unexpected TensorFlow third_party/repo.bzl; requalify the shell patch' >&2; exit 1; }"
)
PATCHED_ARCHIVE = UPSTREAM_ARCHIVE.replace(
    "    sha256 = TENSORFLOW_SHA256,",
    f"    patch_cmds = [{json.dumps(PATCH_COMMAND)}],\n"
    "    sha256 = TENSORFLOW_SHA256,",
)


def declare_shell_aware_tensorflow(workspace_text: str) -> str:
    if workspace_text.count(PATCHED_ARCHIVE) == 1:
        return workspace_text
    if workspace_text.count(UPSTREAM_ARCHIVE) != 1:
        raise RuntimeError("Unexpected TensorFlow archive in WORKSPACE; requalify the shell patch")
    return workspace_text.replace(UPSTREAM_ARCHIVE, PATCHED_ARCHIVE, 1)


def verify_shell_aware_tensorflow(workspace_text: str) -> None:
    if workspace_text.count(PATCHED_ARCHIVE) != 1:
        raise RuntimeError("TensorFlow archive does not use the configured shell; requalify")
