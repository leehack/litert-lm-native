import unittest

from tensorflow_shell_patch import (
    PATCHED_ARCHIVE,
    UPSTREAM_ARCHIVE,
    declare_shell_aware_tensorflow,
    verify_shell_aware_tensorflow,
)
from upstream_workspace_fixture import UPSTREAM_WORKSPACE


class TensorFlowShellPatchTest(unittest.TestCase):
    def test_patch_adds_the_shell_command_once_and_is_idempotent(self) -> None:
        patched = declare_shell_aware_tensorflow(UPSTREAM_WORKSPACE)
        self.assertEqual(patched.count(PATCHED_ARCHIVE), 1)
        self.assertIn('ctx.os.environ.get(\\"BAZEL_SH\\", \\"bash\\")', patched)
        self.assertEqual(declare_shell_aware_tensorflow(patched), patched)
        verify_shell_aware_tensorflow(patched)

    def test_unexpected_or_unpatched_archives_are_rejected(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Unexpected TensorFlow archive"):
            declare_shell_aware_tensorflow(UPSTREAM_WORKSPACE.replace(UPSTREAM_ARCHIVE, ""))
        with self.assertRaisesRegex(RuntimeError, "configured shell"):
            verify_shell_aware_tensorflow(UPSTREAM_WORKSPACE)


if __name__ == "__main__":
    unittest.main()
