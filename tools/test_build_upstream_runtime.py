from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import DEFAULT, MagicMock, patch

import build_upstream_runtime
import package_upstream_prebuilts
import source_carry_state
import windows_ml_drift_patch
from asr_overlap_patch import source_patch_manifest
from bazel_repository_provenance import HTTP_ARCHIVE, UPSTREAM_REGISTRY
from litert_lm_symbols import ANDROID_OPENCL_SAMPLER_SYMBOLS, ANDROID_WEBGPU_SAMPLER_SYMBOLS
from litert_source_pins import (
    LITERT_ARCHIVE_SHA256,
    LITERT_REF,
)
from source_patch_utils import apply_source_patch
from test_runtime_dependency_utils import write_elf_with_exports
from test_source_carry_state import APPLIERS, PLATFORMS, TAG, write_digest_tree
from upstream_workspace_fixture import (
    ML_DRIFT_PATCH_DECLARATION,
    ML_DRIFT_SHA_LINE,
    UPSTREAM_WORKSPACE,
)
from windows_ml_drift_patch import ML_DRIFT_ARCHIVE_SHA256, ML_DRIFT_REF
from xnnpack_pf32_sme2_patch import XNNPACK_COMMIT, XNNPACK_SHA256, verify_patched_xnnpack_archive


def patched_workspace(*, npu: bool = False) -> str:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "WORKSPACE").write_text(UPSTREAM_WORKSPACE, encoding="utf-8")
        build_upstream_runtime.patch_upstream_workspace(
            root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True, patch_npu=npu,
            patch_android_ndk_api=True,
        )
        return (root / "WORKSPACE").read_text(encoding="utf-8")


class BuildUpstreamRuntimeTest(unittest.TestCase):
    def test_windows_bazel_uses_git_bash_and_respects_an_explicit_shell(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            program_files = Path(temp) / "Program Files"
            default_shell = program_files / "Git" / "bin" / "bash.exe"
            default_shell.parent.mkdir(parents=True)
            default_shell.touch()
            for override in (None, r"C:\custom\bash.exe"):
                with self.subTest(override=override):
                    environ = {"ProgramFiles": str(program_files)}
                    if override is not None:
                        environ["BAZEL_SH"] = override
                    windows = SimpleNamespace(name="nt", environ=environ)
                    with patch.object(build_upstream_runtime, "os", windows), patch.object(
                        build_upstream_runtime.subprocess, "run"
                    ) as run:
                        build_upstream_runtime.run(["bazel", "sync"], Path("."))
                    self.assertEqual(run.call_args.kwargs["env"]["BAZEL_SH"], override or str(default_shell))

    def test_windows_bazel_reports_a_missing_default_shell(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            program_files = Path(temp) / "Program Files"
            default_shell = program_files / "Git" / "bin" / "bash.exe"
            windows = SimpleNamespace(name="nt", environ={"ProgramFiles": str(program_files)})
            with patch.object(build_upstream_runtime, "os", windows), patch.object(
                build_upstream_runtime.subprocess, "run"
            ) as run:
                with self.assertRaisesRegex(
                    RuntimeError, rf"{re.escape(str(default_shell))}.*Set BAZEL_SH",
                ):
                    build_upstream_runtime.run(["bazel", "sync"], Path("."))
                run.assert_not_called()

    def test_source_build_rejects_an_older_compatibility_tag(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "historical native release ref"):
            build_upstream_runtime.build_runtime(Path("missing"), "macos", "arm64", "v0.20.0", None)

    def test_android_workspace_pins_ndk_api_28(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "WORKSPACE"
            workspace.write_text(UPSTREAM_WORKSPACE, encoding="utf-8")
            build_upstream_runtime.patch_upstream_workspace(
                root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True,
            )
            unpinned = workspace.read_text(encoding="utf-8")
            expected = unpinned.replace(
                "    path = ANDROID_NDK_PATH,",
                "    api_level = 28,\n    path = ANDROID_NDK_PATH,",
            )
            with self.assertRaisesRegex(RuntimeError, "android_ndk_repository.*requalify"):
                build_upstream_runtime.verify_carried_dependency_pins(root, TAG, "android")
            for _ in range(2):
                build_upstream_runtime.patch_upstream_workspace(root, patch_android_ndk_api=True)
                self.assertEqual(workspace.read_text(encoding="utf-8"), expected)
                build_upstream_runtime.verify_carried_dependency_pins(root, TAG, "android")

    def test_android_workspace_rejects_drifted_ndk_declarations(self) -> None:
        block = (
            'maybe(\n    android_ndk_repository,\n    name = "androidndk",\n'
            '    path = ANDROID_NDK_PATH,\n)'
        )
        for replacement in (
            "",
            block + "\n" + block,
            block.replace("ANDROID_NDK_PATH", "OTHER_NDK_PATH"),
            block.replace("    path =", "    api_level = 31,\n    path ="),
            block + '\nandroid_ndk_repository(name="androidndk", api_level=31)',
        ):
            with self.subTest(replacement=replacement), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                workspace = root / "WORKSPACE"
                original = UPSTREAM_WORKSPACE.replace(block, replacement)
                self.assertNotEqual(original, UPSTREAM_WORKSPACE)
                workspace.write_text(original, encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "android_ndk_repository.*requalify"):
                    build_upstream_runtime.patch_upstream_workspace(root, patch_android_ndk_api=True)
                self.assertEqual(workspace.read_text(encoding="utf-8"), original)

    def test_android_build_checks_executor_actions_before_compiling(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
            build_upstream_runtime,
            verify_carried_dependency_pins=DEFAULT,
            patch_android_automatic_gpu=DEFAULT,
            apply_npu_placement=DEFAULT,
            apply_npu_resolved_settings=DEFAULT,
            patch_upstream_workspace=DEFAULT,
            patch_asr_untimed_overlap=DEFAULT,
            source_carries_prepared=MagicMock(return_value=False),
            patch_stream_finish_reason=DEFAULT,
            patch_stream_usage=DEFAULT,
            patch_huggingface_token_bytes=DEFAULT,
            apply_android_gpu_safety=DEFAULT,
            apply_gpu_resource_status=DEFAULT,
            materialize_git_lfs_libraries=DEFAULT,
            bazel_command=DEFAULT,
            prepare_bridge_package=DEFAULT,
            fetch_audited_archives=DEFAULT,
            verify_executor_compile_actions=DEFAULT,
            run=DEFAULT,
        ) as calls:
            root = Path(temp)
            calls["bazel_command"].return_value = ["bazel"]
            calls["materialize_git_lfs_libraries"].return_value = 0
            calls["prepare_bridge_package"].return_value = []
            calls["run"].side_effect = [SimpleNamespace(stdout="graph"), RuntimeError("Bazel build reached")]
            with self.assertRaisesRegex(RuntimeError, "Bazel build reached"):
                build_upstream_runtime.build_runtime(root, "android", "arm64", "v0.21.0", "8")
            calls["patch_android_automatic_gpu"].assert_called_once_with(root, "v0.21.0")
            calls["verify_executor_compile_actions"].assert_called_once_with("graph")
            query, build = (call.args[0] for call in calls["run"].call_args_list)
            self.assertIn("aquery", query)
            self.assertIn("build", build)
            self.assertEqual(query[query.index("aquery") + 1:-4], build[build.index("build") + 1:-1])
            self.assertNotIn("--//runtime/executor:gpu_accelerator=webgpu", build)

            calls["run"].reset_mock(side_effect=True)
            calls["verify_executor_compile_actions"].side_effect = RuntimeError("unexpected GPU backend")
            with self.assertRaisesRegex(RuntimeError, "unexpected GPU backend"):
                build_upstream_runtime.build_runtime(root, "android", "x64", "v0.21.0", "8")
            self.assertEqual(calls["run"].call_count, 1)

    def test_android_v019_build_rejects_a_runtime_without_both_gpu_samplers(self) -> None:
        both = ANDROID_OPENCL_SAMPLER_SYMBOLS + ANDROID_WEBGPU_SAMPLER_SYMBOLS
        published = ANDROID_OPENCL_SAMPLER_SYMBOLS + [
            f"{symbol}_Static" for symbol in ANDROID_WEBGPU_SAMPLER_SYMBOLS]
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "libLiteRtLm.so"
            write_elf_with_exports(output, published)
            with self.assertRaisesRegex(RuntimeError, r"LiteRtTopKWebGpuSampler_Create,.*#120"):
                build_upstream_runtime.validate_android_gpu_samplers(output, "android", "v0.19.1")
            build_upstream_runtime.validate_android_gpu_samplers(output, "android", "v0.18.1")
            build_upstream_runtime.validate_android_gpu_samplers(output, "linux", "v0.19.1")
            write_elf_with_exports(output, both)
            build_upstream_runtime.validate_android_gpu_samplers(output, "android", "v0.19.1")
            with patch.object(build_upstream_runtime, "validate_exported_symbols"), \
                 patch.object(build_upstream_runtime, "validate_in_process_litert_linkage"), \
                 patch.object(build_upstream_runtime, "validate_android_global_visibility"), \
                 patch.object(build_upstream_runtime, "validate_elf_symbol_visibility"), \
                 patch.object(build_upstream_runtime, "validate_android_api_floor"), \
                 patch.dict(os.environ, {"ANDROID_NDK_HOME": temp}), \
                 patch.object(build_upstream_runtime, "validate_android_gpu_environment_teardown"):
                build_upstream_runtime.validate_runtime(output, "android", "v0.19.1", "arm64")
                write_elf_with_exports(output, published)
                with self.assertRaisesRegex(RuntimeError, "#120"):
                    build_upstream_runtime.validate_runtime(output, "android", "v0.19.1", "arm64")

    def test_android_v0201_build_requires_the_opencl_device_record(self) -> None:
        record = build_upstream_runtime.OPENCL_DEVICE_RECORD_FORMAT
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "libLiteRtLm.so"
            output.write_bytes(b"[%s:%d] " + record + b"\0")
            build_upstream_runtime.validate_android_opencl_device_record(output, "android", "v0.21.0")
            output.write_bytes(b"[%s:%d] Created default OpenCL device.\0")
            with self.assertRaisesRegex(RuntimeError, "lacks the OpenCL device record"):
                build_upstream_runtime.validate_android_opencl_device_record(output, "android", "v0.21.0")
            for platform, tag in (("linux", "v0.21.0"), ("android", "v0.20.0"), ("android", "v0.19.1")):
                with self.subTest(platform=platform, tag=tag):
                    build_upstream_runtime.validate_android_opencl_device_record(output, platform, tag)

    def test_in_process_litert_define_matches_bazel_config_setting(self) -> None:
        bazel = (build_upstream_runtime.REPO_ROOT / "native/bridge/BUILD.bazel").read_text()
        setting = re.search(
            r'name = "in_process_litert",\s*define_values = \{"([^"]+)": "true"\}', bazel)
        self.assertIsNotNone(setting)
        script = Path(build_upstream_runtime.__file__).read_text()
        self.assertIn(f'"--define={setting.group(1)}=true"', script)

    def test_v019_runtime_must_not_import_shared_litert(self) -> None:
        cases = (("linux", ["libLiteRt.so", "libc.so.6"], ["libwebgpu_dawn.so", "libc.so.6"]),
                 ("android", ["libLiteRt.so", "libc.so"], ["libwebgpu_dawn.so", "libc.so"]),
                 ("windows", {"libLiteRt.dll": frozenset()}, {"KERNEL32.dll": frozenset()}),
                 ("macos", ["@rpath/libLiteRtLm.dylib", "@rpath/libLiteRt.dylib"],
                  ["@rpath/libLiteRtLm.dylib", "@rpath/libwebgpu_dawn.dylib"]),
                 ("ios", ["@rpath/LiteRtLm.framework/LiteRtLm", "@rpath/LiteRt.framework/LiteRt"],
                  ["@rpath/LiteRtLm.framework/LiteRtLm", "/usr/lib/libc++.1.dylib"]))
        for platform, shared, static in cases:
            with self.subTest(platform=platform):
                output = Path("host")
                with self._imports(shared):
                    with self.assertRaisesRegex(RuntimeError, "#111"):
                        build_upstream_runtime.validate_in_process_litert_linkage(output, platform, "v0.19.1")
                    build_upstream_runtime.validate_in_process_litert_linkage(output, platform, "v0.18.1")
                with self._imports(static):
                    build_upstream_runtime.validate_in_process_litert_linkage(output, platform, "v0.19.1")

    def test_main_rejects_shared_litert_on_both_build_paths(self) -> None:
        for source_root in (True, False):
            with self.subTest(source_root=source_root), tempfile.TemporaryDirectory() as temp:
                argv = ["build_upstream_runtime.py", "--upstream-tag", "v0.21.0",
                        "--platform", "linux", "--arch", "x64"]
                if source_root:
                    argv += ["--source-root", temp]
                with patch("sys.argv", argv), \
                     patch.object(build_upstream_runtime, "download_upstream", return_value=Path(temp)), \
                     patch.object(build_upstream_runtime, "build_runtime", return_value=Path(temp) / "libLiteRtLm.so"), \
                     patch.object(build_upstream_runtime, "validate_source_c_api_exports"), \
                     patch.object(build_upstream_runtime, "validate_exported_symbols"), \
                     patch.object(build_upstream_runtime, "stage_runtime") as stage, \
                     self._imports(["libLiteRt.so"]):
                    with self.assertRaisesRegex(RuntimeError, "#111"):
                        build_upstream_runtime.main()
                stage.assert_not_called()

    def _imports(self, imported):
        stack = ExitStack()
        stack.enter_context(patch.object(build_upstream_runtime, "elf_needed_libraries", return_value=imported))
        stack.enter_context(patch.object(build_upstream_runtime, "macho_needed_libraries", return_value=imported))
        stack.enter_context(patch.object(build_upstream_runtime.windows_runtime, "read_pe",
                                         return_value=SimpleNamespace(all_imports=lambda: imported)))
        return stack

    def test_linux_stages_matching_prebuilt_core_even_over_stale_copy(self) -> None:
        for arch, target in (("x64", "linux_x86_64"), ("arm64", "linux_arm64")):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                stage = root / "bin" / "linux" / arch
                stage.mkdir(parents=True)
                host = stage / "libLiteRtLm.so"
                host.write_bytes(b"\x7fELFhost")
                core = stage / "libLiteRt.so"
                core.write_bytes(b"stale source-built core")
                prebuilt = root / "source" / "prebuilt" / target / "libLiteRt.so"
                prebuilt.parent.mkdir(parents=True)
                prebuilt.write_bytes(b"\x7fELFmatching upstream core")
                with patch.object(build_upstream_runtime, "BIN_DIR", root / "bin"), \
                     patch.object(build_upstream_runtime, "elf_needed_libraries", side_effect=lambda p: ["libLiteRt.so"] if p.name == "libLiteRtLm.so" else []), \
                     patch.object(build_upstream_runtime, "find_runtime_dependency") as fallback:
                    build_upstream_runtime.stage_runtime_dependencies(host, root / "source", "linux", arch)
                    self.assertEqual(core.read_bytes(), b"\x7fELFmatching upstream core")
                    fallback.assert_not_called()
                    prebuilt.write_bytes(b"version https://git-lfs.github.com/spec/v1")
                    with self.assertRaisesRegex(RuntimeError, "Matching upstream Linux"):
                        build_upstream_runtime.stage_runtime_dependencies(host, root / "source", "linux", arch)
                    prebuilt.unlink()
                    with self.assertRaisesRegex(RuntimeError, "Matching upstream Linux"):
                        build_upstream_runtime.stage_runtime_dependencies(host, root / "source", "linux", arch)
                    fallback.assert_not_called()

    def test_workspace_accepts_upstream_v017_zlib_mirrors(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "WORKSPACE"
            text = ('http_archive(\n    name = "minizip",\n    urls = [\n'
                    '        "https://mirror.bazel.build/zlib.net/fossils/zlib-1.3.1.tar.gz",\n'
                    f'        "{build_upstream_runtime.ZLIB_URL}",\n    ],\n)\n')
            workspace.write_text(text)
            build_upstream_runtime.patch_upstream_workspace(
                root)
            self.assertEqual(workspace.read_text(), text)
            workspace.write_text(text.replace(build_upstream_runtime.ZLIB_URL, "https://invalid.example/zlib"))
            with self.assertRaisesRegex(RuntimeError, "Expected zlib URL"):
                build_upstream_runtime.patch_upstream_workspace(
                    root)

    def test_source_archive_filename_never_contains_the_raw_ref_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = build_upstream_runtime.source_archive_path(
                root, "refs/tags/x/../../escape"
            )

            self.assertEqual(archive.parent, root)
            self.assertNotIn("refs", archive.name)
            self.assertNotIn("..", archive.name)
            self.assertRegex(archive.name, r"^LiteRT-LM-[0-9a-f]{64}\.tar\.gz$")

    def test_workspace_applies_litert_carries_only_to_the_audited_pin(self) -> None:
        original = UPSTREAM_WORKSPACE
        base_patches = (
            '"@//bridge:litert_xnnpack_fresh_cache_v020.patch", '
            '"@//bridge:litert_windows_anonymous_mmap_v0201.patch", '
            '"@//bridge:litert_windows_mmap_handle_v0201.patch", '
            '"@//bridge:litert_gpu_buffer_limit_v021.patch"'
        )
        npu_patches = (
            base_patches + ', "@//bridge:npu_placement_litert_v020.patch", '
            '"@//bridge:litert_opencl_device_record_v0201.patch"'
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = root / "WORKSPACE"
            workspace.write_text(original, encoding="utf-8")
            build_upstream_runtime.patch_upstream_workspace(
                root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True,
                patch_android_ndk_api=True,
            )
            prepared = workspace.read_text(encoding="utf-8")
            build_upstream_runtime.patch_upstream_workspace(
                root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True,
                patch_android_ndk_api=True,
            )
            text = workspace.read_text(encoding="utf-8")
            self.assertEqual(text, prepared)
            self.assertEqual(text.count(ML_DRIFT_PATCH_DECLARATION + ML_DRIFT_SHA_LINE), 1)
            self.assertEqual(text, patched_workspace())
            self.assertEqual(text.count('name = "litert"'), 1)
            self.assertEqual(text.count('name = "XNNPACK"'), 1)
            self.assertIn(f"    patches = [{base_patches}],\n    sha256 = LITERT_SHA256,", text)
            self.assertEqual(text.count('    patch_args = ["-p1"],\n    patches = [\n'), 1)
            self.assertEqual(text.count('    patch_args = ["-p1"],\n    patches = ["@//bridge:'), 2)
            self.assertIn("    patch_cmds = [", text)
            for _ in range(2):
                build_upstream_runtime.patch_upstream_workspace(
                    root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True,
                    patch_npu=True, patch_android_ndk_api=True,
                )
            text = workspace.read_text(encoding="utf-8")
            self.assertEqual(text, patched_workspace(npu=True))
            self.assertEqual(text.count("    patch_args = "), 3)
            self.assertIn(f"    patches = [{npu_patches}],\n    sha256 = LITERT_SHA256,", text)
            self.assertNotIn("litert.patch", text)
            self.assertEqual(
                re.findall(r'^    name = "(XNNPACK|litert)",$', text, re.MULTILINE),
                ["XNNPACK", "litert"],
            )

            for label, drifted in (
                ("empty patches", original.replace(
                    "    sha256 = LITERT_SHA256,", "    patches = [],\n    sha256 = LITERT_SHA256,")),
                ("upstream patch", original.replace(
                    "    sha256 = LITERT_SHA256,",
                    '    patches = ["@//third_party/litert:litert.patch"],\n    sha256 = LITERT_SHA256,')),
                ("strip level only", original.replace(
                    "    sha256 = LITERT_SHA256,", '    patch_args = ["-p1"],\n    sha256 = LITERT_SHA256,')),
            ):
                with self.subTest(label=label):
                    workspace.write_text(drifted, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, "Unexpected LiteRT patch list"):
                        build_upstream_runtime.patch_upstream_workspace(root, patch_litert_carries=True)
                    self.assertEqual(workspace.read_text(encoding="utf-8"), drifted)

            for pin, digest in (("LITERT_REF", LITERT_REF),
                                ("LITERT_SHA256", LITERT_ARCHIVE_SHA256)):
                with self.subTest(pin=pin):
                    drift = original.replace(digest, "0" * len(digest))
                    workspace.write_text(drift, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, f"Unexpected {pin}"):
                        build_upstream_runtime.patch_upstream_workspace(
                            root, patch_litert_carries=True,
                        )
                    self.assertEqual(workspace.read_text(encoding="utf-8"), drift)

    def test_build_requires_the_ml_drift_declaration_on_prepared_trees(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
            build_upstream_runtime,
            source_carries_prepared=MagicMock(return_value=True),
            bazel_command=DEFAULT,
        ) as calls:
            calls["bazel_command"].side_effect = RuntimeError("Bazel reached")
            root = Path(temp)
            workspace = root / "WORKSPACE"
            for platform, arch in build_upstream_runtime.RUNTIME_TARGETS:
                with self.subTest(platform=platform, arch=arch):
                    calls["bazel_command"].reset_mock()
                    prepared_without_ml_drift = patched_workspace(npu=platform == "android").replace(
                        ML_DRIFT_PATCH_DECLARATION, "",
                    )
                    workspace.write_text(prepared_without_ml_drift, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, "Unexpected ML Drift archive patch_args"):
                        build_upstream_runtime.build_runtime(root, platform, arch, TAG, "4")
                    calls["bazel_command"].assert_not_called()
                    self.assertEqual(workspace.read_text(encoding="utf-8"), prepared_without_ml_drift)

    def test_build_verifies_ml_drift_archive_without_editing_prepared_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.multiple(
            build_upstream_runtime,
            source_carries_prepared=MagicMock(return_value=True),
            materialize_git_lfs_libraries=MagicMock(return_value=0),
            bazel_command=MagicMock(return_value=["bazel"]),
            prepare_bridge_package=MagicMock(return_value=[]),
            fetch_audited_archives=DEFAULT,
            run=DEFAULT,
        ) as calls:
            root = Path(temp)
            calls["run"].side_effect = RuntimeError("Bazel reached")
            workspace = root / "WORKSPACE"
            for platform, arch in build_upstream_runtime.RUNTIME_TARGETS:
                with self.subTest(platform=platform, arch=arch):
                    original = patched_workspace(npu=platform == "android")
                    workspace.write_text(original, encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, "Bazel reached"):
                        build_upstream_runtime.build_runtime(root, platform, arch, TAG, "4")
                    command = calls["run"].call_args.args[0]
                    if platform == "windows":
                        self.assertIn("--config=windows_x86_64", command)
                        self.assertNotIn("--config=windows", command)
                    if platform == "ios":
                        self.assertIn("--ios_minimum_os=13.0", command)
                        self.assertFalse(any("FST_CONSTRAINTS" in option for option in command))
                    pins = calls["fetch_audited_archives"].call_args.args[-1]
                    self.assertIn("ml_drift", pins)
                    self.assertEqual(pins["ml_drift"],
                                     (ML_DRIFT_ARCHIVE_SHA256, f"ml-drift-{ML_DRIFT_REF}"))
                    self.assertEqual(workspace.read_text(encoding="utf-8"), original)

    def test_source_root_verifies_resolved_archives_before_compilation(self) -> None:
        workspace = patched_workspace()

        tree_hash = (
            "c9120d92534177495742ddadfe47ad41e013b170cf24f283cbc37993caed5dcc"
            if os.name == "nt" else
            "3489273db3277fb16b56b64c093c6bebb8344a98838149fe93b71ebc41caccb9"
        )

        def resolved_archive(name: str, digest: str, prefix: str,
                             reported_tree_hash: str = tree_hash) -> dict:
            return {
                "original_rule_class": HTTP_ARCHIVE,
                "original_attributes": {"name": name},
                "repositories": [{
                    "rule_class": HTTP_ARCHIVE,
                    "output_tree_hash": reported_tree_hash,
                    "attributes": {"name": name, "sha256": digest, "strip_prefix": prefix},
                }],
            }

        litert = resolved_archive("litert", LITERT_ARCHIVE_SHA256, f"LiteRT-{LITERT_REF}")
        xnnpack = resolved_archive("XNNPACK", XNNPACK_SHA256, f"XNNPACK-{XNNPACK_COMMIT}")
        ml_drift = resolved_archive("ml_drift", ML_DRIFT_ARCHIVE_SHA256, f"ml-drift-{ML_DRIFT_REF}")
        wrong = resolved_archive("litert", "0" * 64, f"LiteRT-{LITERT_REF}")
        wrong_tree = resolved_archive("litert", LITERT_ARCHIVE_SHA256, f"LiteRT-{LITERT_REF}", "f" * 64)
        local = {**litert, "original_rule_class": "local_repository"}
        archive_cases = (
            ("pinned", [litert, xnnpack], "compilation reached"),
            ("override", [xnnpack], "Bazel did not resolve @litert from its pinned archive"),
            ("digest mismatch", [wrong, xnnpack], "Bazel resolved @litert from an unexpected archive"),
            ("tree hash mismatch", [wrong_tree, xnnpack], "Bazel output tree hash mismatch for @litert"),
            ("changed tree", [litert, xnnpack], "Bazel output tree hash mismatch for @XNNPACK"),
            ("missing tree", [litert, xnnpack], "Could not hash Bazel output tree for @XNNPACK"),
            ("wrong rule", [local, xnnpack], "Bazel resolved @litert from an unexpected archive"),
            ("missing XNNPACK", [litert], "Bazel did not resolve @XNNPACK from its pinned archive"),
        )
        link_cases = {
            "dangling absolute link": None,
            "absolute link stat failure": ("stat", errno.EIO),
            "absolute link open failure": ("open", errno.EACCES),
            "absolute link disappeared after stat": ("open", errno.ENOENT),
            "absolute link read failure": ("read", errno.EIO),
            "Windows absolute link loop": ("stat", errno.EINVAL, 1921),
            "Windows invalid parameter": ("stat", errno.EINVAL, 87),
        }
        link_archive_cases = [(label, [], "compilation reached") for label in link_cases]
        for label, records, message in (*archive_cases, *link_archive_cases):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temp, patch.multiple(
                build_upstream_runtime,
                patch_asr_untimed_overlap=DEFAULT,
                source_carries_prepared=MagicMock(return_value=False),
                patch_stream_finish_reason=DEFAULT,
                patch_stream_usage=DEFAULT,
                patch_huggingface_token_bytes=DEFAULT,
                apply_android_gpu_safety=DEFAULT,
                apply_gpu_resource_status=DEFAULT,
                materialize_git_lfs_libraries=DEFAULT,
                run=DEFAULT,
            ) as calls, ExitStack() as faults:
                root = Path(temp)
                output_base = root / "bazel output"
                target = root / "referent"
                fault = link_cases.get(label)
                if label in link_cases:
                    if fault:
                        target.write_bytes(b"referent contents\n")
                    target_text = target.as_posix() if os.name == "nt" else os.fsencode(target).decode("latin-1")
                    # A link-only report would let an incorrectly suppressed fault reach compilation.
                    child_hash = hashlib.sha256(f"source.txtl{target_text}".encode("utf-16-le")).hexdigest()
                    link_hash = hashlib.sha256(f"coded{child_hash}".encode("utf-16-le")).hexdigest()
                    records = [
                        resolved_archive("litert", LITERT_ARCHIVE_SHA256, f"LiteRT-{LITERT_REF}", link_hash),
                        xnnpack,
                    ]
                for name in ("litert", "XNNPACK", "ml_drift"):
                    if label == "missing tree" and name == "XNNPACK":
                        continue
                    directory = output_base / "external" / name / "code"
                    directory.mkdir(parents=True)
                    source = directory / "source.txt"
                    if label in link_cases and name == "litert":
                        source.symlink_to(target)
                        continue
                    contents = b"changed\n" if label == "changed tree" and name == "XNNPACK" else b"archive contents\n"
                    source.write_bytes(contents)
                    source.chmod(0o644)
                if fault:
                    operation, error_number, *windows_error = fault
                    if windows_error != [1921]:
                        message = r"Could not hash Bazel output tree for @litert: "
                    real_stat, real_open = Path.stat, Path.open

                    def stat_path(path, *args, **kwargs):
                        if path == target:
                            error = OSError(error_number, os.strerror(error_number), str(path))
                            if windows_error:
                                error.winerror = windows_error[0]
                            raise error
                        return real_stat(path, *args, **kwargs)

                    def open_path(path, *args, **kwargs):
                        if path != target:
                            return real_open(path, *args, **kwargs)
                        if operation == "open":
                            raise OSError(error_number, os.strerror(error_number), str(path))
                        stream = MagicMock()
                        stream.__enter__.return_value.read.side_effect = OSError(
                            error_number, os.strerror(error_number),
                        )
                        return stream

                    if operation == "stat":
                        faults.enter_context(patch.object(Path, "stat", autospec=True, side_effect=stat_path))
                    else:
                        faults.enter_context(patch.object(Path, "open", autospec=True, side_effect=open_path))
                (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
                (root / ".bazelrc").write_text(
                    f"common {UPSTREAM_REGISTRY}\n"
                    "try-import %workspace%/.bazelrc.user\n"
                    "build:macos --cxxopt=-std=c++20\n"
                    "build --repo_env=HERMETIC_PYTHON_VERSION=3.13\n",
                    encoding="utf-8",
                )
                (root / ".bazelrc.user").write_text(
                    "common --override_repository=litert=alternate_repo\n", encoding="utf-8",
                )
                calls["materialize_git_lfs_libraries"].return_value = 0

                def run(command, cwd, *, capture_output=False):
                    self.assertEqual(cwd, root.resolve())
                    self.assertIn("--nohome_rc", command)
                    self.assertIn("--nosystem_rc", command)
                    self.assertIn("--noworkspace_rc", command)
                    self.assertIn("--noenable_bzlmod", command)
                    cfg = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--bazelrc="))
                    rc = Path(cfg).read_text(encoding="utf-8")
                    self.assertIn("build:macos --cxxopt=-std=c++20", rc)
                    self.assertIn("sync --repo_env=HERMETIC_PYTHON_VERSION=3.13", rc)
                    self.assertNotIn("--registry", rc)
                    self.assertNotIn(".bazelrc.user", rc)
                    if "build" in command:
                        raise RuntimeError("compilation reached")
                    if "info" in command:
                        self.assertTrue(capture_output)
                        self.assertEqual(command[-1], "output_base")
                        return subprocess.CompletedProcess(command, 0, stdout=f"{output_base}\n")
                    self.assertIn("sync", command)
                    self.assertIn("--only=litert", command)
                    self.assertIn("--only=XNNPACK", command)
                    resolved = next(
                        arg.split("=", 1)[1] for arg in command
                        if arg.startswith("--experimental_repository_resolved_file=")
                    )
                    self.assertIn("--only=ml_drift", command)
                    report = json.dumps([*records, ml_drift], indent=5)
                    # Bazel emits internal Starlark objects for unrelated rules.
                    report = report[:-2] + ',\n     {"unrelated": <unknown object>}\n]'
                    Path(resolved).write_text("resolved = " + report + "\n", encoding="utf-8")

                calls["run"].side_effect = run
                args = ["build_upstream_runtime.py", "--source-root", str(root),
                        "--upstream-tag", "v0.21.0", "--platform", "macos", "--arch", "arm64"]
                with patch("sys.argv", args), self.assertRaisesRegex(RuntimeError, message) as failure:
                    build_upstream_runtime.main()
                compilations = [call for call in calls["run"].call_args_list if "build" in call.args[0]]
                self.assertEqual(len(compilations), int(message == "compilation reached"))
                if fault and message != "compilation reached":
                    self.assertIn(repr(str(target)), str(failure.exception))
                    cause = failure.exception.__cause__
                    self.assertIsInstance(cause, OSError)
                    self.assertEqual(cause.errno, error_number)
                    self.assertEqual(cause.filename, str(target))
                    if windows_error:
                        self.assertEqual(cause.winerror, windows_error[0])

    def test_source_root_rejects_workspace_rc_repository_overrides_before_bazel(self) -> None:
        workspace = patched_workspace()
        fixtures = (
            ("build --override_repository=litert=alternate_repo", "override_repository"),
            ("build:macos --override_repository XNNPACK=alternate_repo", "override_repository"),
            ("common --registry=https://example.invalid/registry", "registry"),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
            args = ["build_upstream_runtime.py", "--source-root", str(root),
                    "--upstream-tag", "v0.21.0", "--platform", "macos", "--arch", "arm64"]
            for fixture, option in fixtures:
                with self.subTest(fixture=fixture), patch("sys.argv", args), patch.multiple(
                    build_upstream_runtime,
                    patch_asr_untimed_overlap=DEFAULT,
                    source_carries_prepared=MagicMock(return_value=False),
                    patch_stream_finish_reason=DEFAULT,
                    patch_stream_usage=DEFAULT,
                    patch_huggingface_token_bytes=DEFAULT,
                    apply_android_gpu_safety=DEFAULT,
                    apply_gpu_resource_status=DEFAULT,
                    materialize_git_lfs_libraries=DEFAULT,
                    run=DEFAULT,
                ) as calls:
                    calls["materialize_git_lfs_libraries"].return_value = 0
                    calls["run"].side_effect = RuntimeError("Bazel reached")
                    (root / ".bazelrc").write_text(fixture + "\n", encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, rf"Unexpected Bazel rc option --{option}"):
                        build_upstream_runtime.main()
                    calls["run"].assert_not_called()

    def test_build_routes_reject_identical_workspace_files_before_patching(self) -> None:
        workspace = patched_workspace()
        with tempfile.TemporaryDirectory() as temp:
            work_dir = Path(temp)
            root = work_dir / "source"
            root.mkdir()
            for name in ("WORKSPACE", "WORKSPACE.bazel"):
                (root / name).write_text(workspace, encoding="utf-8")
            message = "both WORKSPACE and WORKSPACE.bazel"

            args = ["build_upstream_runtime.py", "--source-root", str(root),
                    "--upstream-tag", "v0.21.0", "--platform", "macos", "--arch", "arm64"]
            with self.subTest(route="prepared"), patch("sys.argv", args), patch.object(
                build_upstream_runtime, "patch_asr_untimed_overlap",
                side_effect=RuntimeError("reached source patching"),
            ) as patch_source, patch.object(build_upstream_runtime, "run") as run:
                with self.assertRaisesRegex(RuntimeError, message):
                    build_upstream_runtime.main()
                patch_source.assert_not_called()
                run.assert_not_called()

            with self.subTest(route="archive"), patch.object(
                build_upstream_runtime, "download_to_path",
            ), patch.object(build_upstream_runtime.tarfile, "open"), patch.object(
                build_upstream_runtime, "patch_upstream_workspace",
                side_effect=RuntimeError("reached workspace patching"),
            ) as patch_workspace:
                with self.assertRaisesRegex(RuntimeError, message):
                    build_upstream_runtime.download_upstream("v0.21.0", "v0.21.0", work_dir)
                patch_workspace.assert_not_called()

            with self.subTest(route="verifier"), self.assertRaisesRegex(RuntimeError, message):
                build_upstream_runtime.verify_carried_dependency_pins(
                    root, "v0.21.0",
                )

            for name in ("WORKSPACE", "WORKSPACE.bazel"):
                self.assertEqual((root / name).read_text(encoding="utf-8"), workspace)

    def test_source_root_rejects_dependency_archive_drift_before_bazel(self) -> None:
        parent_ref = "d0ef0ad58bd87565a92000feef5be758505af84f"
        parent_sha = "778916714cd43383f2204bc2f5114e18a25035b3f84b157776898e788bb2d49f"
        patched = patched_workspace()
        cases = (
            ("alternate LiteRT archive", "v0.21.0", patched.replace(LITERT_REF, parent_ref)
             .replace(LITERT_ARCHIVE_SHA256, parent_sha), "Unexpected LITERT_REF"),
            ("changed LiteRT digest", "v0.21.0",
             patched.replace(LITERT_ARCHIVE_SHA256, parent_sha), "Unexpected LITERT_SHA256"),
            ("archive overrides digest", "v0.21.0",
             patched.replace("sha256 = LITERT_SHA256,", f'sha256 = "{parent_sha}",'),
             "Unexpected LiteRT archive sha256"),
            ("shadowed LiteRT revision", "v0.21.0",
             f'LITERT_REF="{parent_ref}"\n' + patched, "Unexpected LITERT_REF"),
            ("XNNPACK digest drift", "v0.21.0",
             patched.replace(XNNPACK_SHA256, "0" * 64), "Unexpected XNNPACK archive"),
            ("XNNPACK owner patches missing", "v0.21.0",
             UPSTREAM_WORKSPACE.replace(
                 "    sha256 = LITERT_SHA256,",
                 '    patch_args = ["-p1"],\n    patches = ' + build_upstream_runtime.litert_patch_list()
                 + "\n    sha256 = LITERT_SHA256,"),
             "Unexpected XNNPACK archive"),
            ("LiteRT carries missing", "v0.21.0", UPSTREAM_WORKSPACE,
             "Unexpected LiteRT patch list"),
        )
        for label, tag, workspace, message in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as temp, patch.multiple(
                build_upstream_runtime,
                patch_asr_untimed_overlap=DEFAULT,
                patch_stream_finish_reason=DEFAULT,
                patch_stream_usage=DEFAULT,
                patch_huggingface_token_bytes=DEFAULT,
                apply_android_gpu_safety=DEFAULT,
                apply_gpu_resource_status=DEFAULT,
                materialize_git_lfs_libraries=DEFAULT,
                run=DEFAULT,
            ) as calls:
                root = Path(temp)
                args = ["build_upstream_runtime.py", "--source-root", str(root),
                        "--upstream-tag", tag, "--platform", "macos", "--arch", "arm64"]
                calls["materialize_git_lfs_libraries"].return_value = 0
                calls["run"].side_effect = RuntimeError("Bazel reached")
                (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
                with patch("sys.argv", args), self.assertRaisesRegex(RuntimeError, message):
                    build_upstream_runtime.main()
                calls["run"].assert_not_called()

    def test_source_carries_apply_once_and_are_verified_before_bazel(self) -> None:
        workspace = (
            patched_workspace()
            + f'"{build_upstream_runtime.ZLIB_GITHUB_MIRROR_URL}"\n'
        )
        for platform in PLATFORMS:
            stock, prepared = source_carry_state.expected_source_digests(platform, TAG)
            for is_prepared, digests in ((True, prepared), (False, stock)):
                with (
                    self.subTest(platform=platform, prepared=is_prepared),
                    tempfile.TemporaryDirectory() as temp,
                    ExitStack() as mocks,
                ):
                    root = Path(temp)
                    workspace_path = root / "WORKSPACE"
                    workspace_path.write_text(workspace, encoding="utf-8")
                    write_digest_tree(root, digests)
                    mocks.enter_context(patch.object(source_carry_state, "source_sha256", bytes.decode))
                    appliers = {
                        carry: mocks.enter_context(patch.object(build_upstream_runtime, name))
                        for carry, name in APPLIERS.items()
                    }
                    mocks.enter_context(patch.object(
                        build_upstream_runtime, "materialize_git_lfs_libraries", return_value=0,
                    ))
                    bazel = mocks.enter_context(patch.object(
                        build_upstream_runtime, "bazel_command", side_effect=RuntimeError("Bazel reached"),
                    ))
                    arch = "x64" if platform in ("linux", "windows") else "arm64"
                    with self.assertRaisesRegex(
                        RuntimeError, "Bazel reached" if is_prepared else "requalify",
                    ):
                        build_upstream_runtime.build_runtime(root, platform, arch, TAG, None)

                    self.assertEqual(bazel.called, is_prepared)
                    expected = set() if is_prepared else set(source_carry_state.source_carry_order(platform))
                    self.assertEqual({carry for carry, mock in appliers.items() if mock.called}, expected)
                    expected_workspace = workspace
                    if is_prepared and platform == "android":
                        expected_workspace = workspace.replace(
                            build_upstream_runtime.litert_patch_list(),
                            build_upstream_runtime.litert_patch_list(npu=True),
                        )
                    self.assertEqual(workspace_path.read_text(encoding="utf-8"), expected_workspace)

    def test_non_android_builds_refuse_the_android_npu_patch_list(self) -> None:
        workspace = (
            patched_workspace()
        ).replace(
            build_upstream_runtime.litert_patch_list(),
            build_upstream_runtime.litert_patch_list(npu=True),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
            for platform in (None, "android"):
                build_upstream_runtime.verify_carried_dependency_pins(root, TAG, platform)
            for platform in PLATFORMS[1:]:
                with (
                    self.subTest(platform=platform),
                    patch.object(
                        build_upstream_runtime, "source_carries_prepared",
                        side_effect=RuntimeError("reached source carries"),
                    ) as verify_carries,
                ):
                    arch = "x64" if platform in ("linux", "windows") else "arm64"
                    with self.assertRaisesRegex(RuntimeError, "fresh --source-root"):
                        build_upstream_runtime.build_runtime(root, platform, arch, TAG, None)
                    verify_carries.assert_not_called()
                    self.assertEqual((root / "WORKSPACE").read_text(encoding="utf-8"), workspace)

    def test_ml_drift_build_verifies_materialized_postimages(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mldfix-") as temp, patch.multiple(
            build_upstream_runtime,
            source_carries_prepared=MagicMock(return_value=True),
            materialize_git_lfs_libraries=MagicMock(return_value=0),
            bazel_command=MagicMock(return_value=["bazel"]),
            prepare_bridge_package=MagicMock(return_value=[]),
            fetch_audited_archives=DEFAULT,
            verify_xnnpack_postimages=DEFAULT,
            verify_litert_carry_postimages=DEFAULT,
            verify_executor_compile_actions=DEFAULT,
            run=DEFAULT,
        ) as calls:
            output_base = Path(temp) / "output_base"
            exec_root = output_base / "execroot" / "litert_lm"
            (exec_root / "bazel-out").mkdir(parents=True)
            root = Path(temp) / "source"
            root.mkdir()
            (root / "bazel-out").symlink_to(exec_root / "bazel-out", target_is_directory=True)
            repository = output_base / "external" / "ml_drift"
            header = repository / "ml_drift/common/task/weights_layout.h"
            header.parent.mkdir(parents=True)
            mismatch = "ML Drift carry postimage mismatch for ml_drift/common/task/weights_layout.h"
            for (platform, arch), target in build_upstream_runtime.RUNTIME_TARGETS.items():
                workspace = patched_workspace(npu=platform == "android")
                (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
                output = root / target["output"]
                output.parent.mkdir(parents=True, exist_ok=True)
                output.touch()
                for label in ("missing header", "changed header"):
                    with self.subTest(platform=platform, arch=arch, archive=label):
                        if label == "missing header":
                            header.unlink(missing_ok=True)
                        else:
                            header.write_bytes(b"WeightsLayout layout;\n")
                        with self.assertRaisesRegex(RuntimeError, mismatch):
                            build_upstream_runtime.build_runtime(root, platform, arch, TAG, "4")
                        self.assertIn("build", calls["run"].call_args.args[0])

            stock = os.environ.get("ML_DRIFT_CARRY_SOURCE")
            if stock:
                for name in windows_ml_drift_patch.SOURCES:
                    shutil.copyfile(Path(stock) / name, repository / name)
                patch_file = Path(__file__).resolve().parents[1] / windows_ml_drift_patch.PATCH_PATH
                apply_source_patch(repository, patch_file)
                for (platform, arch), target in build_upstream_runtime.RUNTIME_TARGETS.items():
                    with self.subTest(platform=platform, arch=arch, archive="patched tree"):
                        workspace = patched_workspace(npu=platform == "android")
                        (root / "WORKSPACE").write_text(workspace, encoding="utf-8")
                        output = build_upstream_runtime.build_runtime(root, platform, arch, TAG, "4")
                        self.assertEqual(output, root / target["output"])

    def test_litert_carry_postimages_fail_on_drift_or_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output_base = Path(temp) / "output_base"
            source_root = Path(temp) / "source"
            exec_root = output_base / "execroot" / "litert_lm"
            (exec_root / "bazel-out").mkdir(parents=True)
            source_root.mkdir()
            (source_root / "bazel-out").symlink_to(exec_root / "bazel-out", target_is_directory=True)
            sources = {}
            files = {}
            mmap_source = "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc"
            carried = (build_upstream_runtime.FRESH_CACHE_SOURCES
                       | build_upstream_runtime.GPU_BUFFER_LIMIT_SOURCES
                       | build_upstream_runtime.NPU_SOURCES
                       | build_upstream_runtime.OPENCL_DEVICE_RECORD_SOURCES)
            for name in (*carried, mmap_source):
                postimage = name.encode() + b"\n"
                sources[name] = ("", build_upstream_runtime.source_sha256(postimage))
                file = output_base / "external" / "litert" / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(postimage.replace(b"\n", b"\r\n"))
                files[name] = file

            with patch.multiple(
                build_upstream_runtime,
                NPU_SOURCES={name: sources[name] for name in build_upstream_runtime.NPU_SOURCES},
                GPU_BUFFER_LIMIT_SOURCES={
                    name: sources[name] for name in build_upstream_runtime.GPU_BUFFER_LIMIT_SOURCES},
                FRESH_CACHE_SOURCES={name: sources[name] for name in build_upstream_runtime.FRESH_CACHE_SOURCES},
                OPENCL_DEVICE_RECORD_SOURCES={
                    name: sources[name] for name in build_upstream_runtime.OPENCL_DEVICE_RECORD_SOURCES},
                WINDOWS_ANONYMOUS_MMAP_SOURCES={mmap_source: ("", "0" * 64)},
                WINDOWS_MMAP_HANDLE_SOURCES={mmap_source: sources[mmap_source]},
            ):
                build_upstream_runtime.verify_litert_carry_postimages(source_root, npu=True)
                build_upstream_runtime.verify_litert_carry_postimages(source_root)
                for name, file in files.items():
                    with self.subTest(file=file.name):
                        npu = name in (build_upstream_runtime.NPU_SOURCES
                                       | build_upstream_runtime.OPENCL_DEVICE_RECORD_SOURCES)
                        original = file.read_bytes()
                        file.write_bytes(b"wrong postimage")
                        with self.assertRaisesRegex(RuntimeError, f"postimage mismatch for .*{file.name}"):
                            build_upstream_runtime.verify_litert_carry_postimages(source_root, npu=npu)
                        file.unlink()
                        with self.assertRaisesRegex(RuntimeError, f"postimage mismatch for .*{file.name}"):
                            build_upstream_runtime.verify_litert_carry_postimages(source_root, npu=npu)
                        file.write_bytes(original)

    def test_windows_stages_materialized_runtime_dlls_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source_dir = root / "source" / "prebuilt" / "windows_x86_64"
            source_dir.mkdir(parents=True)
            (source_dir / "LiteRt.dll").write_bytes(b"runtime")
            (source_dir / "LiteRt.lib").write_bytes(b"link-library")
            output = root / "bin"

            with patch.object(build_upstream_runtime, "BIN_DIR", output), \
                 patch.object(build_upstream_runtime, "stage_windows_dxc"):
                build_upstream_runtime.stage_windows_runtime_dependencies(
                    root / "source",
                    "x64",
                )

            self.assertEqual(
                (output / "windows" / "x64" / "LiteRt.dll").read_bytes(),
                b"runtime",
            )
            self.assertFalse(
                (output / "windows" / "x64" / "LiteRt.lib").exists()
            )

    def test_v020_source_build_stages_the_pinned_dawn_correction(self) -> None:
        with patch.object(
            package_upstream_prebuilts, "apply_prebuilt_override"
        ) as apply_override:
            build_upstream_runtime.stage_runtime_overrides("v0.21.0", "android", "arm64")
        apply_override.assert_called_once()
        selected = apply_override.call_args.args[0]
        self.assertEqual(selected.target_path, "bin/android/arm64/libwebgpu_dawn.so")
        self.assertEqual(selected.sha256, "7282aacdb076ce89f0c9d93107a145b991b99eb1dfbd5b5746dd0d99466ab3c3")

    def test_runtime_override_is_filtered_to_the_target(self) -> None:
        with patch.object(
            build_upstream_runtime,
            "apply_prebuilt_overrides",
            return_value=1,
        ) as apply_overrides:
            build_upstream_runtime.stage_runtime_overrides(
                "v0.16.0",
                "android",
                "arm64",
            )

        apply_overrides.assert_called_once_with(
            "v0.16.0",
            platform="android",
            arch="arm64",
        )


@unittest.skipUnless(
    os.environ.get("LITERT_LM_CARRY_SOURCE"),
    "set the exact upstream source root to audit carry reruns",
)
class SourceRootRerunTest(unittest.TestCase):
    def fresh(self, temp: str) -> Path:
        source = Path(os.environ["LITERT_LM_CARRY_SOURCE"])
        root = Path(temp) / "source"
        paths = {
            entry["source"] for entry in source_patch_manifest("v0.21.0")
            if "@" not in entry["source"]
        }
        paths.add("WORKSPACE")
        for path in paths:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / path, root / path)
        build_upstream_runtime.patch_upstream_workspace(
            root, patch_xnnpack_pf32_sme2=True, patch_litert_carries=True, patch_android_ndk_api=True,
        )
        return root

    def prepare(self, root: Path, platform: str, message: str = "Bazel reached") -> None:
        arch = "x64" if platform in ("linux", "windows") else "arm64"
        with (
            patch.object(build_upstream_runtime, "materialize_git_lfs_libraries", return_value=0),
            patch.object(
                build_upstream_runtime, "bazel_command", side_effect=RuntimeError("Bazel reached"),
            ),
            self.assertRaisesRegex(RuntimeError, message),
        ):
            build_upstream_runtime.build_runtime(root, platform, arch, "v0.21.0", None)

    def snapshot(self, root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file()
        }

    def test_rerun_reaches_bazel_without_touching_the_tree(self) -> None:
        for platform in ("android", "ios", "linux", "macos", "windows"):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as temp:
                root = self.fresh(temp)
                self.prepare(root, platform)
                prepared = self.snapshot(root)
                self.prepare(root, platform)
                self.assertEqual(self.snapshot(root), prepared)

    def test_non_android_source_tree_reuses_common_carries_untouched(self) -> None:
        for have, want in (("linux", "windows"), ("windows", "macos")):
            with self.subTest(have=have, want=want), tempfile.TemporaryDirectory() as temp:
                root = self.fresh(temp)
                self.prepare(root, have)
                prepared = self.snapshot(root)
                self.prepare(root, want)
                self.assertEqual(self.snapshot(root), prepared)

    def test_reused_trees_are_refused_untouched(self) -> None:
        for have, want in (
            ("android", "linux"), ("linux", "android"),
            ("android", "windows"), ("windows", "android"),
        ):
            with self.subTest(have=have, want=want), tempfile.TemporaryDirectory() as temp:
                root = self.fresh(temp)
                self.prepare(root, have)
                prepared = self.snapshot(root)
                self.prepare(root, want, "fresh --source-root")
                self.assertEqual(self.snapshot(root), prepared)
        for platform in ("android", "ios", "linux", "macos", "windows"):
            with self.subTest(interrupted=platform), tempfile.TemporaryDirectory() as temp:
                root = self.fresh(temp)
                with patch.object(
                    build_upstream_runtime, "patch_huggingface_token_bytes",
                    side_effect=RuntimeError("interrupted"),
                ):
                    self.prepare(root, platform, "interrupted")
                partial = self.snapshot(root)
                self.prepare(root, platform, "fresh --source-root")
                self.assertEqual(self.snapshot(root), partial)


if __name__ == "__main__":
    unittest.main()
