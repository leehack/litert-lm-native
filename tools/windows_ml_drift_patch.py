"""Verify the ML Drift archive that Windows and Apple builds compile."""

import re

ML_DRIFT_REF = "22c0ba79714537e735efaa5cbb79589f066d5c95"
ML_DRIFT_ARCHIVE_SHA256 = "6782a316f061d34240ae9226e77b6bfe7066fb13eda723f0109e43a9e85bd1c1"

ARCHIVE_HEADER = 'http_archive(\n    name = "ml_drift",\n'


def verify_windows_ml_drift_workspace(workspace: str) -> None:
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

    # The pinned archive already carries the Metal buffer limit and the MSVC
    # Vulkan sentinel fixes; an upstream patch here would be an unaudited source change.
    patched = re.findall(r"^[ \t]*(patch_args|patches|patch_cmds)[ \t]*=", body, re.MULTILINE)
    if patched:
        raise RuntimeError(
            f"Unexpected ML Drift {patched[0]}; requalify the Windows and Apple sources")
