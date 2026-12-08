import ast
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import windows_ml_drift_patch
from asr_overlap_patch import source_sha256
from windows_ml_drift_patch import ARCHIVE_HEADER, ML_DRIFT_ARCHIVE_SHA256, ML_DRIFT_REF, SOURCE, verify_postimage

PATCH_COMMANDS = r"""    patch_cmds = [
        "sed -i.bak -e 's|\"@//ml_drift_delegate/|\"@litert//ml_drift_delegate/|g' ml_drift/common/task/BUILD ml_drift/common/kernels/BUILD && rm -f ml_drift/common/task/BUILD.bak ml_drift/common/kernels/BUILD.bak",
        # Add external/ml_drift to flatc include paths for gl_inference_context_cc_fbs.
        "sed -i.bak -e 's|\"-I .\",|\"-I .\", \"-I external/ml_drift\",|g' ml_drift/gl/BUILD && rm -f ml_drift/gl/BUILD.bak",
        # Avoid passing -ldl to MSVC linker on Windows in opencl_wrapper.
        "grep -q '\"//conditions:default\": \\[\"-ldl\"\\],' ml_drift/cl/BUILD && sed -i.bak -e 's|\"//conditions:default\": \\[\"-ldl\"\\],|\"@platforms//os:windows\": [], \"//conditions:default\": [\"-ldl\"],|g' ml_drift/cl/BUILD && rm -f ml_drift/cl/BUILD.bak",
        # Avoid int -> uint32_t narrowing conversion in VulkanInfo default member initializers on MSVC.
        "grep -q 'uint32_t api_version.* = -1;' ml_drift/common/gpu_info.h && sed -i.bak -e 's|uint32_t api_version\\(.*\\) = -1;|uint32_t api_version\\1 = static_cast<uint32_t>(-1);|g' ml_drift/common/gpu_info.h && rm -f ml_drift/common/gpu_info.h.bak",
    ],
"""
ORIGINAL_PATCH_COMMANDS = r"""    patch_cmds = [
        "sed -i -e 's|\"@//ml_drift_delegate/|\"@litert//ml_drift_delegate/|g' ml_drift/common/task/BUILD ml_drift/common/kernels/BUILD",
    ],
"""
WORKSPACE = (
    f'ML_DRIFT_COMMIT = "{ML_DRIFT_REF}"\n'
    f'ML_DRIFT_SHA256 = "{ML_DRIFT_ARCHIVE_SHA256}"\n'
    + ARCHIVE_HEADER
    + PATCH_COMMANDS
    + '    sha256 = ML_DRIFT_SHA256,\n'
      '    strip_prefix = "ml-drift-" + ML_DRIFT_COMMIT,\n'
      '    urls = [\n'
      '        "https://github.com/google-ai-edge/ml-drift/archive/" + ML_DRIFT_COMMIT + ".tar.gz",\n'
      '    ],\n'
      ')\n'
)
ORIGINAL_WORKSPACE = WORKSPACE.replace(PATCH_COMMANDS, ORIGINAL_PATCH_COMMANDS)


class WindowsMlDriftPatchTest(unittest.TestCase):
    def test_verifies_the_upstream_archive_without_injecting_a_patch(self):
        self.assertIsNone(windows_ml_drift_patch.verify_windows_ml_drift_workspace(WORKSPACE))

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

    def test_requires_exact_vulkan_command_inside_patch_cmds(self):
        changed = WORKSPACE.replace("static_cast<uint32_t>", "static_cast<uint64_t>")
        misplaced = ORIGINAL_WORKSPACE + PATCH_COMMANDS
        for case, workspace in (("original tag", ORIGINAL_WORKSPACE), ("changed cast", changed),
                                ("outside archive", misplaced)):
            with self.subTest(case=case), self.assertRaisesRegex(RuntimeError, "patch_cmds"):
                windows_ml_drift_patch.verify_windows_ml_drift_workspace(workspace)

    def test_rejects_conflicting_patch_attributes(self):
        for attribute in ("patches", "patch_args"):
            conflict = WORKSPACE.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + f"    {attribute} = [],\n")
            with self.subTest(attribute=attribute), self.assertRaisesRegex(RuntimeError, attribute):
                windows_ml_drift_patch.verify_windows_ml_drift_workspace(conflict)

    @unittest.skipUnless(os.environ.get("LITERT_ML_DRIFT_SOURCE"),
                         "requires the exact unpatched ML Drift source")
    def test_upstream_command_produces_the_audited_postimage(self):
        upstream = Path(os.environ["LITERT_ML_DRIFT_SOURCE"]) / SOURCE
        commands = ast.literal_eval(re.search(r"\[.*\]", PATCH_COMMANDS, re.S)[0])
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            source = repo / SOURCE
            source.parent.mkdir(parents=True)
            source.write_bytes(upstream.read_bytes())
            self.assertEqual(
                source_sha256(source.read_bytes()),
                "79b3ac29d5d39272c360acab54a57267e2c934f00af5bfc76ffb9a672d7bac8e",
            )
            with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                verify_postimage(repo)
            subprocess.run(["bash", "-c", commands[-1]], cwd=repo, check=True)
            verify_postimage(repo)
            with source.open("ab") as changed:
                changed.write(b"\n")
            with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                verify_postimage(repo)


if __name__ == "__main__":
    unittest.main()
