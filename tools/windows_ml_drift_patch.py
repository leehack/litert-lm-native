"""Verify the upstream ML Drift Vulkan sentinel fix for Windows builds."""

import ast
import hashlib
import re
from pathlib import Path

ML_DRIFT_REF = "1b18771f44c0be3d972847b31a80f6dc3d6964b5"
ML_DRIFT_ARCHIVE_SHA256 = "0a7384901754a4ee84220561bcf5447fde4363cbc8a42c94743f183d178feb30"
SOURCE = "ml_drift/common/gpu_info.h"
POSTIMAGE_SHA256 = "d45e6b51c7782fd9b46fe598f50e661f459b696ab05a4e25dc5c66c84060bd36"

ARCHIVE_HEADER = 'http_archive(\n    name = "ml_drift",\n'
VULKAN_SENTINEL_COMMAND = (
    "grep -q 'uint32_t api_version.* = -1;' ml_drift/common/gpu_info.h && "
    r"sed -i.bak -e 's|uint32_t api_version\(.*\) = -1;|uint32_t api_version\1 = static_cast<uint32_t>(-1);|g'"
    " ml_drift/common/gpu_info.h && rm -f ml_drift/common/gpu_info.h.bak"
)


def verify_windows_ml_drift_workspace(workspace: str) -> None:
    archives = list(re.finditer(
        rf'^{re.escape(ARCHIVE_HEADER)}(.*?)^\)$', workspace,
        re.MULTILINE | re.DOTALL,
    ))
    if (len(archives) != 1 or len(re.findall(
            r'^[ \t]+name[ \t]*=[ \t]*"ml_drift"[ \t]*,',
            workspace, re.MULTILINE)) != 1):
        raise RuntimeError("Expected one ML Drift archive; requalify the Windows build")
    archive = archives[0]
    for name, expected in (("ML_DRIFT_COMMIT", ML_DRIFT_REF),
                           ("ML_DRIFT_SHA256", ML_DRIFT_ARCHIVE_SHA256)):
        assignments = list(re.finditer(rf'^{name}[ \t]*=[ \t]*(.*)$', workspace, re.MULTILINE))
        if (len(assignments) != 1 or assignments[0][1] != f'"{expected}"'
                or assignments[0].start() >= archive.start()):
            raise RuntimeError(f"Unexpected {name}; requalify the Windows build")

    attributes = {
        "sha256": "ML_DRIFT_SHA256,",
        "strip_prefix": '"ml-drift-" + ML_DRIFT_COMMIT,',
        "urls": ('[\n        "https://github.com/google-ai-edge/ml-drift/archive/"'
                 ' + ML_DRIFT_COMMIT + ".tar.gz",\n    ],'),
    }
    body = archive[1]
    for name, expected in attributes.items():
        declarations = re.findall(rf'^[ \t]+{name}[ \t]*=', body, re.MULTILINE)
        if (len(declarations) != 1 or
                not re.search(rf'^    {name} = {re.escape(expected)}$', body, re.MULTILINE)):
            raise RuntimeError(f"Unexpected ML Drift archive {name}; requalify the Windows build")

    # Bazel runs patches before patch_cmds, whose Vulkan fix expects the original sentinel.
    for attribute in ("patches", "patch_args"):
        if re.search(rf"^[ \t]*{attribute}[ \t]*=", body, re.MULTILINE):
            raise RuntimeError(f"Unexpected ML Drift {attribute}; requalify the Windows build")

    patch_lists = re.findall(r"^[ \t]*patch_cmds[ \t]*=", body, re.MULTILINE)
    patch_cmds = re.search(r"^    patch_cmds = (\[\n.*?^    \]),$", body, re.MULTILINE | re.DOTALL)
    diagnostic = "Expected upstream ML Drift Vulkan sentinel fix in patch_cmds; requalify the Windows build"
    if len(patch_lists) != 1 or patch_cmds is None:
        raise RuntimeError(diagnostic)
    try:
        commands = ast.literal_eval(patch_cmds[1])
    except (ValueError, SyntaxError) as error:
        raise RuntimeError(diagnostic) from error
    if commands.count(VULKAN_SENTINEL_COMMAND) != 1:
        raise RuntimeError(diagnostic)


def verify_postimage(repository: Path) -> None:
    source = repository / SOURCE
    if (not source.is_file() or
            hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != POSTIMAGE_SHA256):
        raise RuntimeError(f"ML Drift Windows postimage mismatch for {SOURCE}; requalify")
