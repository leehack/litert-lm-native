import ast
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tensorflow_shell_patch import (
    PATCHED_ARCHIVE,
    UPSTREAM_ARCHIVE,
    declare_shell_aware_tensorflow,
    verify_shell_aware_tensorflow,
)
from upstream_workspace_fixture import UPSTREAM_WORKSPACE


POSIX_SHELL = shutil.which("sh")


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

    @unittest.skipUnless(POSIX_SHELL, "the Bazel patch command requires a POSIX shell")
    def test_patch_command_requires_exactly_one_audited_call(self) -> None:
        patched = declare_shell_aware_tensorflow(UPSTREAM_WORKSPACE)
        commands = patched.split("    patch_cmds = ", 1)[1].split("\n    sha256", 1)[0]
        command, = ast.literal_eval(commands.strip().removesuffix(","))
        original = '            res = ctx.execute(["bash", "-c", cmd])\n'
        expected = '            res = ctx.execute([ctx.os.environ.get("BAZEL_SH", "bash"), "-c", cmd])\n'
        prefix = "        for cmd in ctx.attr.patch_cmds:\n"

        for name, calls, succeeds in (
            ("pinned preimage", original, True),
            ("drifted preimage", original.replace('"bash"', '"sh"'), False),
            ("duplicate preimage", original * 2, False),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                repo = Path(temp) / "third_party" / "repo.bzl"
                repo.parent.mkdir()
                repo.write_bytes((prefix + calls).encode())
                result = subprocess.run(
                    [POSIX_SHELL, "-c", command], cwd=temp, capture_output=True, text=True,
                )
                if succeeds:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(repo.read_text(), prefix + expected)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("requalify the shell patch", result.stderr)
                    self.assertEqual(repo.read_text(), prefix + calls)


if __name__ == "__main__":
    unittest.main()
