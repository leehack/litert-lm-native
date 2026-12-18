import unittest

import windows_ml_drift_patch
from upstream_workspace_fixture import UPSTREAM_WORKSPACE as WORKSPACE
from windows_ml_drift_patch import (
    ARCHIVE_HEADER,
    ML_DRIFT_ARCHIVE_SHA256,
    ML_DRIFT_REF,
    verify_windows_ml_drift_workspace,
)


class WindowsMlDriftPatchTest(unittest.TestCase):
    def test_verifies_the_upstream_archive_without_injecting_a_patch(self):
        verify_windows_ml_drift_workspace(WORKSPACE)
        self.assertEqual(WORKSPACE.count(ML_DRIFT_REF), 1)
        self.assertEqual(WORKSPACE.count(ML_DRIFT_ARCHIVE_SHA256), 1)

    def test_rejects_drift_in_archive_identity(self):
        for workspace, diagnostic in (
            (WORKSPACE.replace(ML_DRIFT_REF, "0" * 40), "ML_DRIFT_COMMIT"),
            (WORKSPACE.replace(ML_DRIFT_ARCHIVE_SHA256, "0" * 64), "ML_DRIFT_SHA256"),
            (WORKSPACE.replace('sha256 = ML_DRIFT_SHA256,', 'sha256 = "unbound",'), "archive sha256"),
            (WORKSPACE.replace('strip_prefix = "ml-drift-"', 'strip_prefix = "other-"'), "archive strip_prefix"),
            (WORKSPACE.replace('google-ai-edge/ml-drift', 'other/archive'), "archive urls"),
            (WORKSPACE.replace('"ml_drift"', '"litert"'), "one ML Drift archive"),
            (WORKSPACE + WORKSPACE[WORKSPACE.index(ARCHIVE_HEADER):], "one ML Drift archive"),
        ):
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(RuntimeError, diagnostic):
                windows_ml_drift_patch.verify_windows_ml_drift_workspace(workspace)

    def test_rejects_any_upstream_source_change_to_the_archive(self):
        for attribute in (
            '    patch_args = ["-p1"],\n',
            '    patches = ["@//third_party/ml_drift:metal_buffer_limits.patch"],\n',
            '    patch_cmds = ["sed -i -e s/a/b/ ml_drift/common/gpu_info.h"],\n',
        ):
            workspace = WORKSPACE.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + attribute)
            with self.subTest(attribute=attribute), self.assertRaisesRegex(
                RuntimeError, f"Unexpected ML Drift {attribute.split()[0]}",
            ):
                verify_windows_ml_drift_workspace(workspace)


if __name__ == "__main__":
    unittest.main()
