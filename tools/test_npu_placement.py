import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from npu_placement_patch import LITERT_PATCH, LITERT_SOURCES, LM_PATCH

ROOT = Path(__file__).resolve().parents[1]


class NpuPlacementTest(unittest.TestCase):
    def test_scoped_dispatch_contract(self):
        compiler = shutil.which("clang++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        fixture = ROOT / "tests/npu_placement"
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "placement"
            subprocess.run([
                compiler, "-std=c++17", "-pthread", "-Wall", "-Werror", "-D__ANDROID__",
                "-I", str(ROOT / "native"), "-I", str(fixture / "shim"),
                str(ROOT / "native/bridge/npu_placement.cc"), str(fixture / "contract.cc"),
                "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True)

    def test_bazel_patch_has_a_file_boundary_for_each_litert_source(self):
        patch = (ROOT / LITERT_PATCH).read_text(encoding="utf-8")
        files = re.findall(r"^--- a/(\S+)$", patch, re.MULTILINE)
        bounded_files = re.findall(
            r"^diff --git a/(\S+) b/\1\n(?:index [^\n]+\n)?--- a/\1\n\+\+\+ b/\1$",
            patch,
            re.MULTILINE,
        )
        self.assertCountEqual(files, LITERT_SOURCES.keys())
        self.assertEqual(bounded_files, files)

    def test_litert_patch_observes_completed_primary_dispatch(self):
        patch = (ROOT / LITERT_PATCH).read_text(encoding="utf-8")
        self.assert_postimage_contains(patch, "litert/runtime/compiled_model.cc", """
            auto* turn = observed_primary_ ? litert_lm_native::npu::executing : nullptr;
            litert_lm_native::npu::Scope scope(litert_lm_native::npu::invoking_primary,
                                               turn);
            if (use_interpreter_directly) {
              invoke_status = interp_->Invoke();
        """)
        self.assert_postimage_contains(
            patch, "litert/runtime/dispatch/dispatch_delegate_kernel.cc", """
            LITERT_RETURN_IF_ERROR(litert_lm_native::npu::ObserveSyncDispatch(
                [&] { return LiteRtDispatchInvoke(invocation_context); },
                kLiteRtStatusOk));
            """,
        )

    def test_lm_patch_observes_primary_text_compilation(self):
        patch = (ROOT / LM_PATCH).read_text(encoding="utf-8")
        self.assert_postimage_contains(
            patch, "runtime/executor/llm_litert_npu_compiled_model_executor.cc", """
                LITERT_ASSIGN_OR_RETURN(CompiledModel text_decoder_compiled_model,
                    litert_lm_native::npu::CompilePrimary([&] {
                      return CompiledModel::Create(
                          env, text_decoder_model->Get(), options);
                    }));
            """,
        )
        self.assert_postimage_contains(
            patch, "runtime/executor/llm_litert_compiled_model_executor.cc", """
                auto compiled_model, litert_lm_native::npu::CompilePrimary([&] {
                  return CompiledModel::Create(lrt_env, litert_model->Get(),
                                               compilation_options);
                }));
            """,
        )

    def test_lm_patch_scopes_execution_to_the_turn_in_each_manager(self):
        patch = (ROOT / LM_PATCH).read_text(encoding="utf-8")
        for manager in ("serial", "threaded"):
            path = f"runtime/framework/resource_management/{manager}_execution_manager.cc"
            for task in ("Prefill", "Decode"):
                with self.subTest(manager=manager, task=task):
                    self.assert_postimage_contains(patch, path, f"""
                        litert_lm_native::npu::Scope executing(litert_lm_native::npu::executing,
                                                              turn.get());
                        auto responses = Tasks::{task}(
                    """)

    def assert_postimage_contains(self, patch, path, snippet):
        sections = re.split(r"^--- a/(\S+)\n\+\+\+ b/\1\n", patch, flags=re.MULTILINE)
        files = dict(zip(sections[1::2], sections[2::2]))
        self.assertIn(path, files)
        hunks = re.split(r"^@@[^\n]*\n", files[path], flags=re.MULTILINE)[1:]
        expected = " ".join(snippet.split())
        for hunk in hunks:
            postimage = " ".join(
                line[1:] for line in hunk.splitlines() if line.startswith(("+", " "))
            )
            if expected in " ".join(postimage.split()):
                return
        self.fail(f"{path} has no patched hunk containing {expected}")
