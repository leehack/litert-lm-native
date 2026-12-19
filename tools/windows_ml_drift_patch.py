"""Declare the ML Drift carry and verify the archive that builds compile."""

import hashlib
import re
from pathlib import Path

from source_patch_utils import active_source_carries, source_sha256

ML_DRIFT_REF = "22c0ba79714537e735efaa5cbb79589f066d5c95"
ML_DRIFT_ARCHIVE_SHA256 = "6782a316f061d34240ae9226e77b6bfe7066fb13eda723f0109e43a9e85bd1c1"

PATCH_PATH = "native/bridge/ml_drift_weights_description_init_v021.patch"
SOURCES = {
    "ml_drift/common/task/weights_layout.h": (
        "8324aed17a6e4ffbb4a387c6ed106970b0c97758465d0dc007065414a44e4013",
        "3dac168d48cb42562172085020bb5eae7dcc306b89a86b60f0fffcb8123ffe00",
    ),
    "ml_drift/common/task/weights_layout_test.cc": (
        "4f8adc01273d8322e5517f92f20cd75776d09ad596faf8793b66dceaec93fe26",
        "ec06e830d8cb083af857e4c1b378f563e3e31a20183fdcbd98d1133038e39560",
    ),
}
PATCH_ATTRIBUTES = {
    "patch_args": '["-p1"],',
    "patches": f'["@//bridge:{Path(PATCH_PATH).name}"],',
}

ARCHIVE_HEADER = 'http_archive(\n    name = "ml_drift",\n'


def _ml_drift_archive(workspace: str) -> re.Match[str]:
    archives = list(re.finditer(
        rf'^{re.escape(ARCHIVE_HEADER)}(.*?)^\)$', workspace,
        re.MULTILINE | re.DOTALL,
    ))
    if (len(archives) != 1 or len(re.findall(
            r'^[ \t]+name[ \t]*=[ \t]*"ml_drift"[ \t]*,',
            workspace, re.MULTILINE)) != 1):
        raise RuntimeError("Expected one ML Drift archive; requalify")
    return archives[0]


def _verify_archive(workspace: str, archive: re.Match[str], *, carried: bool) -> None:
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
    if carried:
        attributes.update(PATCH_ATTRIBUTES)

    body = archive[1]
    for name, expected in attributes.items():
        declarations = re.findall(rf'^[ \t]+{name}[ \t]*=', body, re.MULTILINE)
        if (len(declarations) != 1 or
                not re.search(rf'^    {name} = {re.escape(expected)}$', body, re.MULTILINE)):
            raise RuntimeError(f"Unexpected ML Drift archive {name}; requalify")

    patch_attributes = re.findall(
        r"^[ \t]+((?:patch_|remote_patch)\w+|patches)[ \t]*=", body, re.MULTILINE,
    )
    for name in patch_attributes:
        if name not in attributes:
            raise RuntimeError(f"Unexpected ML Drift {name}; requalify the Windows and Apple sources")


def verify_windows_ml_drift_workspace(workspace: str) -> None:
    _verify_archive(workspace, _ml_drift_archive(workspace), carried=True)


def declare_patched_ml_drift(workspace: str) -> str:
    archive = _ml_drift_archive(workspace)
    carried = re.search(r'^[ \t]+(?:patch_args|patches)[ \t]*=', archive[1], re.MULTILINE) is not None
    _verify_archive(workspace, archive, carried=carried)
    if carried:
        return workspace
    declaration = "".join(f"    {name} = {value}\n" for name, value in PATCH_ATTRIBUTES.items())
    body = re.sub(
        r"^    sha256 = ML_DRIFT_SHA256,$",
        declaration + "    sha256 = ML_DRIFT_SHA256,",
        archive[1],
        flags=re.MULTILINE,
    )
    return workspace[:archive.start(1)] + body + workspace[archive.end(1):]


def verify_ml_drift_postimages(repository: Path) -> None:
    for name, (_, postimage) in SOURCES.items():
        source = repository / name
        if not source.is_file() or source_sha256(source.read_bytes()) != postimage:
            raise RuntimeError(f"ML Drift carry postimage mismatch for {name}; requalify")


def weights_description_patch_manifest(compatibility_tag: str) -> list[dict]:
    if not active_source_carries(compatibility_tag):
        return []
    patch_sha256 = hashlib.sha256(
        (Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()
    ).hexdigest()
    return [{
        "id": "ml-drift-weights-description-init",
        "path": PATCH_PATH,
        "sha256": patch_sha256,
        "source": f"ml-drift@{ML_DRIFT_REF}/{name}",
        "preimageSha256Lf": preimage,
        "postimageSha256Lf": postimage,
        "scope": "Source-built ML Drift runtimes; verified on Windows, macOS and iOS",
    } for name, (preimage, postimage) in SOURCES.items()]
