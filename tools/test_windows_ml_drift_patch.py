import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import windows_ml_drift_patch
from asr_overlap_patch import source_sha256
from windows_ml_drift_patch import (
    ARCHIVE_HEADER,
    METAL_BUFFER_LIMITS_LABEL,
    METAL_BUFFER_LIMITS_PATCH_PATH,
    ML_DRIFT_ARCHIVE_SHA256,
    ML_DRIFT_BUILD_PATH,
    ML_DRIFT_REF,
    POSTIMAGES,
    SOURCE,
    VULKAN_SENTINEL_COMMAND,
    verify_postimage,
    verify_windows_ml_drift_workspace,
)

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
METAL_PATCHES = """    patches = [
        # Enforce Metal's 31-buffer binding limit in GpuModelBuilder::Split
        # when Metal argument buffers are disabled (#4886).
        "@//third_party/ml_drift:metal_buffer_limits.patch",
    ],
"""
WORKSPACE = (
    f'ML_DRIFT_COMMIT = "{ML_DRIFT_REF}"\n'
    f'ML_DRIFT_SHA256 = "{ML_DRIFT_ARCHIVE_SHA256}"\n'
    + ARCHIVE_HEADER
    + METAL_PATCHES
    + PATCH_COMMANDS
    + '    sha256 = ML_DRIFT_SHA256,\n'
      '    strip_prefix = "ml-drift-" + ML_DRIFT_COMMIT,\n'
      '    urls = [\n'
      '        "https://github.com/google-ai-edge/ml-drift/archive/" + ML_DRIFT_COMMIT + ".tar.gz",\n'
      '    ],\n'
      ')\n'
)
ORIGINAL_WORKSPACE = WORKSPACE.replace(PATCH_COMMANDS, ORIGINAL_PATCH_COMMANDS)


def write_ml_drift_files(root: Path) -> None:
    fixtures = Path(__file__).parent / "fixtures/ml_drift_v0202"
    for relative in (ML_DRIFT_BUILD_PATH, METAL_BUFFER_LIMITS_PATCH_PATH):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((fixtures / path.name).read_bytes())


class WindowsMlDriftPatchTest(unittest.TestCase):
    def test_verifies_the_upstream_archive_without_injecting_a_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_ml_drift_files(root)
            verify_windows_ml_drift_workspace(WORKSPACE, root)
            single_line = WORKSPACE.replace(METAL_PATCHES, f'    patches = ["{METAL_BUFFER_LIMITS_LABEL}"],\n')
            verify_windows_ml_drift_workspace(single_line, root)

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

    def test_requires_exact_patch_list_and_default_strip_level(self):
        for workspace in (
            WORKSPACE.replace(METAL_PATCHES, ""),
            WORKSPACE.replace(METAL_BUFFER_LIMITS_LABEL, "//different:patch"),
            WORKSPACE.replace(METAL_PATCHES, METAL_PATCHES * 2),
            WORKSPACE.replace(f'"{METAL_BUFFER_LIMITS_LABEL}",', f'"{METAL_BUFFER_LIMITS_LABEL}", "//extra:patch",'),
        ):
            with self.subTest(workspace=workspace), self.assertRaisesRegex(RuntimeError, "metal_buffer_limits"):
                verify_windows_ml_drift_workspace(workspace)

        conflict = WORKSPACE.replace(ARCHIVE_HEADER, ARCHIVE_HEADER + '    patch_args = ["-p0"],\n')
        with self.assertRaisesRegex(RuntimeError, "patch_args"):
            verify_windows_ml_drift_workspace(conflict)

    def test_rejects_workspace_file_drift(self):
        for relative in (ML_DRIFT_BUILD_PATH, METAL_BUFFER_LIMITS_PATCH_PATH):
            with self.subTest(path=relative), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                write_ml_drift_files(root)
                path = root / relative
                data = path.read_bytes()
                path.write_bytes(data.replace(b"\n", b"\r\n"))
                verify_windows_ml_drift_workspace(WORKSPACE, root)
                path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                with self.assertRaisesRegex(RuntimeError, relative):
                    verify_windows_ml_drift_workspace(WORKSPACE, root)
                path.unlink()
                with self.assertRaisesRegex(RuntimeError, relative):
                    verify_windows_ml_drift_workspace(WORKSPACE, root)

    def test_rejects_drift_in_each_materialized_postimage(self):
        data = b"file contents\n"
        digests = dict.fromkeys(POSTIMAGES, hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory() as directory, patch.object(windows_ml_drift_patch, "POSTIMAGES", digests):
            root = Path(directory)
            for relative in digests:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            verify_postimage(root)
            for relative in digests:
                with self.subTest(path=relative):
                    path = root / relative
                    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                    with self.assertRaisesRegex(RuntimeError, relative):
                        verify_postimage(root)
                    path.write_bytes(data)

    @unittest.skipUnless(os.environ.get("LITERT_ML_DRIFT_SOURCE"),
                         "requires the exact unpatched ML Drift source")
    def test_upstream_patch_and_command_produce_the_audited_postimages(self):
        upstream = Path(os.environ["LITERT_ML_DRIFT_SOURCE"])
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            for relative in POSTIMAGES:
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((upstream / relative).read_bytes())
            write_ml_drift_files(repo)
            self.assertEqual(
                source_sha256((repo / SOURCE).read_bytes()),
                "79b3ac29d5d39272c360acab54a57267e2c934f00af5bfc76ffb9a672d7bac8e",
            )
            with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                verify_postimage(repo)
            subprocess.run(
                ["git", "apply", "-p0", METAL_BUFFER_LIMITS_PATCH_PATH], cwd=repo, check=True,
            )
            subprocess.run(["bash", "-c", VULKAN_SENTINEL_COMMAND], cwd=repo, check=True)
            verify_postimage(repo)


if __name__ == "__main__":
    unittest.main()
