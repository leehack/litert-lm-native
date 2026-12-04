import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from asr_overlap_patch import source_sha256
from windows_ml_drift_patch import (
    ARCHIVE_HEADER,
    ML_DRIFT_ARCHIVE_SHA256,
    ML_DRIFT_REF,
    PATCH_ATTRIBUTES,
    PATCH_PATH,
    PREIMAGE_SHA256,
    SOURCE,
    declare_windows_ml_drift_patch,
    verify_postimage,
)

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = (
    f'ML_DRIFT_COMMIT = "{ML_DRIFT_REF}"\n'
    f'ML_DRIFT_SHA256 = "{ML_DRIFT_ARCHIVE_SHA256}"\n'
    + ARCHIVE_HEADER
    + '    patch_cmds = ["echo upstream"],\n'
      '    sha256 = ML_DRIFT_SHA256,\n'
      '    strip_prefix = "ml-drift-" + ML_DRIFT_COMMIT,\n'
      '    urls = [\n'
      '        "https://github.com/google-ai-edge/ml-drift/archive/" + ML_DRIFT_COMMIT + ".tar.gz",\n'
      '    ],\n'
      ')\n'
)


class WindowsMlDriftPatchTest(unittest.TestCase):
    def test_declares_the_patch_only_on_the_exact_archive(self):
        patched = declare_windows_ml_drift_patch(WORKSPACE)
        self.assertEqual(patched, WORKSPACE.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + PATCH_ATTRIBUTES))
        self.assertEqual(declare_windows_ml_drift_patch(patched), patched)
        for workspace, diagnostic in (
            (WORKSPACE.replace(ML_DRIFT_REF, "0" * 40), "ML_DRIFT_COMMIT"),
            (WORKSPACE.replace(ML_DRIFT_ARCHIVE_SHA256, "0" * 64), "ML_DRIFT_SHA256"),
            (WORKSPACE.replace('sha256 = ML_DRIFT_SHA256,', 'sha256 = "unbound",'), "archive sha256"),
            (WORKSPACE.replace('google-ai-edge/ml-drift', 'other/archive'), "archive urls"),
            (WORKSPACE.replace('"ml_drift"', '"litert"'), "one ML Drift archive"),
            (WORKSPACE + WORKSPACE[WORKSPACE.index(ARCHIVE_HEADER):], "one ML Drift archive"),
            (patched.replace('"-p1"', '"-p0"'), "patch list or strip level"),
        ):
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(RuntimeError, diagnostic):
                declare_windows_ml_drift_patch(workspace)

    @unittest.skipUnless(os.environ.get("LITERT_ML_DRIFT_SOURCE"),
                         "requires the exact unpatched ML Drift source")
    def test_patch_applies_to_the_pinned_header_and_checks_the_postimage(self):
        upstream = Path(os.environ["LITERT_ML_DRIFT_SOURCE"]) / SOURCE
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            source = repo / SOURCE
            source.parent.mkdir(parents=True)
            source.write_bytes(upstream.read_bytes())
            self.assertEqual(source_sha256(source.read_bytes()), PREIMAGE_SHA256)
            with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                verify_postimage(repo)
            subprocess.run(["git", "apply", "--check", str(ROOT / PATCH_PATH)], cwd=repo, check=True)
            subprocess.run(["git", "apply", str(ROOT / PATCH_PATH)], cwd=repo, check=True)
            verify_postimage(repo)
            with source.open("ab") as changed:
                changed.write(b"\n")
            with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                verify_postimage(repo)


if __name__ == "__main__":
    unittest.main()
