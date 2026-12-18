"""Run TensorFlow's repository-rule patch_cmds with the configured shell."""

UPSTREAM_ARCHIVE = '''http_archive(
    name = "org_tensorflow",
    patches = ["@//third_party/tensorflow:tensorflow.patch"],
'''
# Windows resolves a bare "bash" to the WSL launcher, which has no distribution
# on CI runners. Native http_archive already uses BAZEL_SH.
PATCHED_ARCHIVE = UPSTREAM_ARCHIVE + r'''    patch_cmds = [
        "sed -i -e 's|ctx.execute(\\[\"bash\", \"-c\", cmd\\])|ctx.execute([ctx.os.environ.get(\"BAZEL_SH\", \"bash\"), \"-c\", cmd])|' third_party/repo.bzl",
    ],
'''


def declare_shell_aware_tensorflow(workspace_text: str) -> str:
    if workspace_text.count(PATCHED_ARCHIVE) == 1:
        return workspace_text
    if workspace_text.count(UPSTREAM_ARCHIVE) != 1:
        raise RuntimeError("Unexpected TensorFlow archive in WORKSPACE; requalify the shell patch")
    return workspace_text.replace(UPSTREAM_ARCHIVE, PATCHED_ARCHIVE, 1)


def verify_shell_aware_tensorflow(workspace_text: str) -> None:
    if workspace_text.count(PATCHED_ARCHIVE) != 1:
        raise RuntimeError("TensorFlow archive does not use the configured shell; requalify")
