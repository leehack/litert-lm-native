"""Carry the unsigned Vulkan version sentinel fix on Windows source builds."""

import hashlib
import re
from pathlib import Path

from source_patch_utils import active_source_carries

ML_DRIFT_REF = "1b18771f44c0be3d972847b31a80f6dc3d6964b5"
ML_DRIFT_ARCHIVE_SHA256 = "0a7384901754a4ee84220561bcf5447fde4363cbc8a42c94743f183d178feb30"
PATCH_PATH = "native/bridge/windows_ml_drift_vulkan_version_v0201.patch"
SOURCE = "ml_drift/common/gpu_info.h"
PREIMAGE_SHA256 = "79b3ac29d5d39272c360acab54a57267e2c934f00af5bfc76ffb9a672d7bac8e"
POSTIMAGE_SHA256 = "d45e6b51c7782fd9b46fe598f50e661f459b696ab05a4e25dc5c66c84060bd36"

ARCHIVE_HEADER = 'http_archive(\n    name = "ml_drift",\n'
PATCH_ATTRIBUTES = (
    '    patch_args = ["-p1"],\n'
    f'    patches = ["@//bridge:{Path(PATCH_PATH).name}"],\n'
)


def declare_windows_ml_drift_patch(workspace: str) -> str:
    archives = list(re.finditer(
        rf'^{re.escape(ARCHIVE_HEADER)}(.*?)^\)$', workspace,
        re.MULTILINE | re.DOTALL,
    ))
    if (len(archives) != 1 or len(re.findall(
            r'^[ \t]+name[ \t]*=[ \t]*"ml_drift"[ \t]*,',
            workspace, re.MULTILINE)) != 1):
        raise RuntimeError("Expected one ML Drift archive; requalify the Windows carry")
    archive = archives[0]
    for name, expected in (("ML_DRIFT_COMMIT", ML_DRIFT_REF),
                           ("ML_DRIFT_SHA256", ML_DRIFT_ARCHIVE_SHA256)):
        assignments = list(re.finditer(rf'^{name}[ \t]*=[ \t]*(.*)$', workspace, re.MULTILINE))
        if (len(assignments) != 1 or assignments[0][1] != f'"{expected}"'
                or assignments[0].start() >= archive.start()):
            raise RuntimeError(f"Unexpected {name}; requalify the Windows carry")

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
            raise RuntimeError(f"Unexpected ML Drift archive {name}; requalify the Windows carry")

    patch_attributes = re.findall(r'^[ \t]+(?:patches|patch_args)[ \t]*=', body, re.MULTILINE)
    if body.startswith(PATCH_ATTRIBUTES) and len(patch_attributes) == 2:
        return workspace
    if patch_attributes:
        raise RuntimeError("Unexpected ML Drift patch list or strip level; requalify the Windows carry")
    return workspace[:archive.start(1)] + PATCH_ATTRIBUTES + workspace[archive.start(1):]


def verify_postimage(repository: Path) -> None:
    source = repository / SOURCE
    if (not source.is_file() or
            hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != POSTIMAGE_SHA256):
        raise RuntimeError(f"ML Drift Windows carry postimage mismatch for {SOURCE}; requalify")


def manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    return [{
        "id": "windows-ml-drift-vulkan-version",
        "path": PATCH_PATH,
        "sha256": hashlib.sha256((Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()).hexdigest(),
        "source": f"ML Drift@{ML_DRIFT_REF}/{SOURCE}",
        "preimageSha256Lf": PREIMAGE_SHA256,
        "postimageSha256Lf": POSTIMAGE_SHA256,
        "scope": "Windows source-built runtimes only; MSVC Vulkan version sentinel initialization",
    }]
