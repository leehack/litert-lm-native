import hashlib
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import windows_ml_drift_patch
from asr_overlap_patch import source_patch_manifest, source_sha256
from source_patch_utils import apply_source_patch
from upstream_workspace_fixture import ML_DRIFT_PATCH_DECLARATION, ML_DRIFT_SHA_LINE
from upstream_workspace_fixture import UPSTREAM_WORKSPACE as WORKSPACE
from windows_ml_drift_patch import (
    ARCHIVE_HEADER,
    ML_DRIFT_ARCHIVE_SHA256,
    ML_DRIFT_REF,
    verify_windows_ml_drift_workspace,
)

REPO = Path(__file__).resolve().parents[1]
PATCH = REPO / "native/bridge/ml_drift_weights_description_init_v021.patch"


class WindowsMlDriftPatchTest(unittest.TestCase):
    def declared_workspace(self) -> str:
        return WORKSPACE.replace(ML_DRIFT_SHA_LINE, ML_DRIFT_PATCH_DECLARATION + ML_DRIFT_SHA_LINE)

    def test_requires_the_audited_archive_patch(self):
        verify_windows_ml_drift_workspace(self.declared_workspace())
        with self.assertRaisesRegex(RuntimeError, "archive patch_args"):
            verify_windows_ml_drift_workspace(WORKSPACE)

    def test_rejects_drift_in_archive_identity(self):
        declared = self.declared_workspace()
        for workspace, diagnostic in (
            (declared.replace(ML_DRIFT_REF, "0" * 40), "ML_DRIFT_COMMIT"),
            (declared.replace(ML_DRIFT_ARCHIVE_SHA256, "0" * 64), "ML_DRIFT_SHA256"),
            (declared.replace('sha256 = ML_DRIFT_SHA256,', 'sha256 = "unbound",'), "archive sha256"),
            (declared.replace('strip_prefix = "ml-drift-"', 'strip_prefix = "other-"'), "archive strip_prefix"),
            (declared.replace('google-ai-edge/ml-drift', 'other/archive'), "archive urls"),
            (declared.replace('"ml_drift"', '"litert"'), "one ML Drift archive"),
            (declared + declared[declared.index(ARCHIVE_HEADER):], "one ML Drift archive"),
        ):
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(RuntimeError, diagnostic):
                verify_windows_ml_drift_workspace(workspace)

    def test_rejects_unaudited_patch_attributes(self):
        declared = self.declared_workspace()
        strip_level, patch_list = ML_DRIFT_PATCH_DECLARATION.splitlines(keepends=True)
        for workspace, attribute in (
            (declared.replace(strip_level, strip_level.replace("-p1", "-p0")), "patch_args"),
            (declared.replace(patch_list, ""), "patches"),
            (declared.replace(PATCH.name, "metal_buffer_limits.patch"), "patches"),
            (declared.replace(ML_DRIFT_PATCH_DECLARATION, ML_DRIFT_PATCH_DECLARATION * 2), "patch_args"),
            (declared.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + '    patch_cmds = [],\n'), "patch_cmds"),
            (declared.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + '    patch_cmds_win = [],\n'), "patch_cmds_win"),
        ):
            with self.subTest(attribute=attribute), self.assertRaisesRegex(
                RuntimeError, f"Unexpected ML Drift.*{attribute}",
            ):
                verify_windows_ml_drift_workspace(workspace)

    def test_manifest_attributes_both_exported_patch_postimages(self):
        data = PATCH.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual(digest, "d89a94ac95e10c64d0232b07d1ea8953732b145a0866686d6c4d84dc7d7de32e")
        bridge_build = PATCH.with_name("BUILD.bazel").read_text(encoding="utf-8")
        exports = bridge_build.partition("exports_files([")[2].partition("])")[0]
        self.assertIn(f'"{PATCH.name}"', exports)
        paths = re.findall(rb"^diff --git a/(\S+) b/\1$", data, re.MULTILINE)
        records = windows_ml_drift_patch.weights_description_patch_manifest("v0.21.0")
        self.assertEqual(len(records), 2)
        self.assertEqual(source_patch_manifest("v0.21.0")[-2:], records)
        self.assertEqual([record["source"] for record in records],
                         [f"ml-drift@{ML_DRIFT_REF}/{path.decode()}" for path in paths])
        for record in records:
            self.assertEqual(record["id"], "ml-drift-weights-description-init")
            self.assertEqual(record["path"], PATCH.relative_to(REPO).as_posix())
            self.assertEqual(record["sha256"], digest)
        self.assertEqual(windows_ml_drift_patch.weights_description_patch_manifest("v0.20.2"), [])

    @unittest.skipUnless(os.environ.get("ML_DRIFT_CARRY_SOURCE"), "requires pinned ML Drift source")
    def test_carry_matches_the_pinned_preimages_and_postimages(self):
        stock = Path(os.environ["ML_DRIFT_CARRY_SOURCE"])
        with tempfile.TemporaryDirectory(prefix="mldfix-") as temp:
            root = Path(temp)
            for name, (preimage, _) in windows_ml_drift_patch.SOURCES.items():
                self.assertEqual(source_sha256((stock / name).read_bytes()), preimage, name)
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(stock / name, target)
            apply_source_patch(root, PATCH)
            for name, (_, postimage) in windows_ml_drift_patch.SOURCES.items():
                self.assertEqual(source_sha256((root / name).read_bytes()), postimage, name)


if __name__ == "__main__":
    unittest.main()
