"""Verify the ML Drift archive and upstream patches for Windows and Apple builds."""

import ast
import hashlib
import re
from pathlib import Path

ML_DRIFT_REF = "1b18771f44c0be3d972847b31a80f6dc3d6964b5"
ML_DRIFT_ARCHIVE_SHA256 = "0a7384901754a4ee84220561bcf5447fde4363cbc8a42c94743f183d178feb30"
SOURCE = "ml_drift/common/gpu_info.h"
ML_DRIFT_BUILD_PATH = "third_party/ml_drift/BUILD"
ML_DRIFT_BUILD_SHA256 = "eeb1eb73f313e418b93f192f6b8e86fb74d35e61128c356c950b899e1d6873e8"
METAL_BUFFER_LIMITS_PATCH_PATH = "third_party/ml_drift/metal_buffer_limits.patch"
METAL_BUFFER_LIMITS_PATCH_SHA256 = "a10aa9bd33ef54cf9b79e9def361145060e0871f7933f867c0bff064e3aa92c7"
METAL_BUFFER_LIMITS_LABEL = "@//third_party/ml_drift:metal_buffer_limits.patch"
POSTIMAGES = {
    SOURCE: "d45e6b51c7782fd9b46fe598f50e661f459b696ab05a4e25dc5c66c84060bd36",
    "ml_drift/common/gpu_info.cc": "d96684ade37d33f39c8f7465e18d88daa9cc50f7eec46e2b3568297ec842ae48",
    "ml_drift/common/gpu_model_builder.cc": "f8e4856c8d482473c03c8813d70b0a9a83d665571eeaa62a0bb719ec5b6cf655",
}
POSTIMAGE_SHA256 = POSTIMAGES[SOURCE]

ARCHIVE_HEADER = 'http_archive(\n    name = "ml_drift",\n'
VULKAN_SENTINEL_COMMAND = (
    "grep -q 'uint32_t api_version.* = -1;' ml_drift/common/gpu_info.h && "
    r"sed -i.bak -e 's|uint32_t api_version\(.*\) = -1;|uint32_t api_version\1 = static_cast<uint32_t>(-1);|g'"
    " ml_drift/common/gpu_info.h && rm -f ml_drift/common/gpu_info.h.bak"
)


def verify_windows_ml_drift_workspace(workspace: str, source_root: Path | None = None) -> None:
    archives = list(re.finditer(
        rf'^{re.escape(ARCHIVE_HEADER)}(.*?)^\)$', workspace,
        re.MULTILINE | re.DOTALL,
    ))
    if (len(archives) != 1 or len(re.findall(
            r'^[ \t]+name[ \t]*=[ \t]*"ml_drift"[ \t]*,',
            workspace, re.MULTILINE)) != 1):
        raise RuntimeError("Expected one ML Drift archive; requalify")
    archive = archives[0]
    for name, expected in (("ML_DRIFT_COMMIT", ML_DRIFT_REF),
                           ("ML_DRIFT_SHA256", ML_DRIFT_ARCHIVE_SHA256)):
        assignments = list(re.finditer(rf'^{name}[ \t]*=[ \t]*(.*)$', workspace, re.MULTILINE))
        if (len(assignments) != 1 or assignments[0][1] != f'"{expected}"'
                or assignments[0].start() >= archive.start()):
            raise RuntimeError(f"Unexpected {name}; requalify")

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
            raise RuntimeError(f"Unexpected ML Drift archive {name}; requalify")

    if re.search(r"^[ \t]*patch_args[ \t]*=", body, re.MULTILINE):
        raise RuntimeError("Unexpected ML Drift patch_args; requalify")
    declarations = re.findall(r"^[ \t]*patches[ \t]*=", body, re.MULTILINE)
    patch_list = re.search(r"^    patches = (\[[^\]]*\]),$", body, re.MULTILINE)
    diagnostic = "Expected exactly the upstream ML Drift metal_buffer_limits patch; requalify"
    if len(declarations) != 1 or patch_list is None:
        raise RuntimeError(diagnostic)
    try:
        patches = ast.literal_eval(patch_list[1])
    except (ValueError, SyntaxError) as error:
        raise RuntimeError(diagnostic) from error
    if patches != [METAL_BUFFER_LIMITS_LABEL]:
        raise RuntimeError(diagnostic)
    if source_root is not None:
        for path, digest in (
            (ML_DRIFT_BUILD_PATH, ML_DRIFT_BUILD_SHA256),
            (METAL_BUFFER_LIMITS_PATCH_PATH, METAL_BUFFER_LIMITS_PATCH_SHA256),
        ):
            if not _matches_sha256(source_root / path, digest):
                raise RuntimeError(f"ML Drift workspace file mismatch for {path}; requalify")

    patch_lists = re.findall(r"^[ \t]*patch_cmds[ \t]*=", body, re.MULTILINE)
    patch_cmds = re.search(r"^    patch_cmds = (\[\n.*?^    \]),$", body, re.MULTILINE | re.DOTALL)
    diagnostic = "Expected upstream ML Drift Vulkan sentinel fix in patch_cmds; requalify"
    if len(patch_lists) != 1 or patch_cmds is None:
        raise RuntimeError(diagnostic)
    try:
        commands = ast.literal_eval(patch_cmds[1])
    except (ValueError, SyntaxError) as error:
        raise RuntimeError(diagnostic) from error
    if commands.count(VULKAN_SENTINEL_COMMAND) != 1:
        raise RuntimeError(diagnostic)


def _matches_sha256(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == expected


def verify_postimage(repository: Path) -> None:
    for path, digest in POSTIMAGES.items():
        if not _matches_sha256(repository / path, digest):
            raise RuntimeError(f"ML Drift postimage mismatch for {path}; requalify")
