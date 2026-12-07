from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SOURCE = REPO_ROOT / "native" / "bridge" / "litert_lm_bridge.c"
BRIDGE_TEST_SOURCE = (
    REPO_ROOT / "native" / "bridge" / "litert_lm_bridge_test.c"
)
ENGINE_SLOT_SOURCE = REPO_ROOT / "native" / "bridge" / "engine_slot.cc"
ENGINE_SLOT_TEST_SOURCE = REPO_ROOT / "native" / "bridge" / "engine_slot_test.cc"
ENGINE_SLOT_EXPORTS = {
    "litert_lm_native_engine_slot_abi_version",
    "litert_lm_native_engine_slot_create",
    "litert_lm_native_engine_slot_create_engine",
    "litert_lm_native_engine_slot_engine",
    "litert_lm_native_engine_slot_release",
    "litert_lm_native_engine_slot_forget",
}
STUB_ENGINE_HEADER = """\
#ifndef STUB_C_ENGINE_H_
#define STUB_C_ENGINE_H_
#ifdef __cplusplus
extern "C" {
#endif
typedef struct LiteRtLmEngine LiteRtLmEngine;
typedef struct LiteRtLmEngineSettings { int unused; } LiteRtLmEngineSettings;
typedef enum LiteRtLmStatusCode {
  kLiteRtLmStatusOk = 0,
  kLiteRtLmStatusInvalidArgument = 1,
  kLiteRtLmStatusInternal = 2,
} LiteRtLmStatusCode;
LiteRtLmStatusCode litert_lm_engine_create(
    const LiteRtLmEngineSettings *settings, LiteRtLmEngine **engine);
void litert_lm_engine_delete(LiteRtLmEngine *engine);
#ifdef __cplusplus
}
#endif
#endif
"""


class LiteRtLmBridgeTest(unittest.TestCase):
    def test_windows_callback_exports_match_header_linkage(self) -> None:
        compiler = shutil.which("clang")
        if compiler is None:
            self.skipTest("Clang is required for Windows COFF validation")
        modes = ((), ("LITERT_LM_STREAM_CHUNK_API",),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API"),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API",
                  "LITERT_LM_C_API_V1"),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API",
                  "LITERT_LM_C_API_V1", "LITERT_LM_USAGE_API"))
        for defines in modes:
            with self.subTest(defines=defines), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                # Only OS/CRT declarations are stubbed: compile the complete
                # production C source and public header for the Windows ABI.
                (root / "stdlib.h").write_text(
                    "#include <stddef.h>\nvoid *malloc(size_t);\n"
                    "void *calloc(size_t, size_t);\nvoid free(void *);\n")
                (root / "string.h").write_text(
                    "#include <stddef.h>\nsize_t strlen(const char *);\n"
                    "void *memcpy(void *, const void *, size_t);\n")
                (root / "windows.h").write_text("void *LoadLibraryA(const char *);\n")
                object_file = root / "bridge.obj"
                subprocess.run([
                    compiler, "--target=x86_64-pc-windows-msvc", "-ffreestanding",
                    "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(root),
                    *(f"-D{define}=1" for define in defines),
                    "-c", str(BRIDGE_SOURCE), "-o", str(object_file),
                ], check=True)
                exports = set(re.findall(rb"/EXPORT:([A-Za-z_][A-Za-z_0-9]*)",
                                         object_file.read_bytes()))
                self.assertEqual(exports, {name.encode() for name in (
                    "stream_proxy_callback_abi_version",
                    "stream_proxy_finish_reason_abi_version",
                    "stream_proxy_load_global", "stream_proxy_create",
                    "stream_proxy_get_finish_reason",
                    "stream_proxy_allocation_failure_abi_version",
                    "stream_proxy_has_allocation_failure",
                    "stream_proxy_delete", "stream_proxy_free_string",
                    "litert_lm_native_in_process_litert_abi_version",
                    "litert_lm_native_text_lora_abi_version",
                    "litert_lm_native_supports_text_lora",
                    "litert_lm_native_usage_abi_version",
                    "litert_lm_native_usage_struct_size",
                    "stream_proxy_get_usage",
                    "litert_lm_native_conversation_get_last_usage",
                )})

    def test_engine_slot_contract(self) -> None:
        compiler = shutil.which("c++") or shutil.which("clang++")
        if compiler is None:
            self.skipTest("A C++ compiler is required for engine slot validation")
        with tempfile.TemporaryDirectory(prefix="litert-lm-engine-slot-") as temp:
            root = Path(temp)
            (root / "c").mkdir()
            (root / "c" / "engine.h").write_text(STUB_ENGINE_HEADER)
            command = [compiler, "-std=c++17", "-pthread", "-Wall", "-Wextra",
                       "-Werror", "-I", str(root), "-I", str(REPO_ROOT / "native"),
                       str(ENGINE_SLOT_SOURCE), str(ENGINE_SLOT_TEST_SOURCE)]
            sanitized = root / "engine_slot_asan"
            probe = subprocess.run(
                command + ["-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                           "-o", str(sanitized)], capture_output=True)
            if probe.returncode == 0:
                executable = sanitized
            else:
                executable = root / "engine_slot_test"
                subprocess.run(command + ["-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_windows_engine_slot_exports_match_header_linkage(self) -> None:
        compiler = shutil.which("clang++")
        if compiler is None:
            self.skipTest("Clang is required for Windows COFF validation")
        with tempfile.TemporaryDirectory(prefix="litert-lm-engine-slot-") as temp:
            root = Path(temp)
            (root / "c").mkdir()
            (root / "c" / "engine.h").write_text(STUB_ENGINE_HEADER)
            # Only the C++ library headers are stubbed: compile the complete
            # production source and public header for the Windows ABI.
            (root / "mutex").write_text(
                "namespace std {\n"
                "struct mutex { void lock() {} void unlock() {} };\n"
                "template <class M> struct lock_guard {\n"
                "  explicit lock_guard(M &m) : m_(m) { m_.lock(); }\n"
                "  ~lock_guard() { m_.unlock(); }\n"
                "  M &m_;\n};\n}\n")
            (root / "new").write_text(
                "#include <stddef.h>\n"
                "namespace std { struct nothrow_t {}; extern const nothrow_t nothrow; }\n"
                "void *operator new(size_t, const std::nothrow_t &) noexcept;\n"
                "inline void *operator new(size_t, void *p) noexcept { return p; }\n")
            object_file = root / "engine_slot.obj"
            subprocess.run([
                compiler, "--target=x86_64-pc-windows-msvc", "-ffreestanding",
                "-std=c++17", "-fno-exceptions", "-fno-rtti", "-Wall", "-Wextra",
                "-Werror", "-nostdinc++", "-I", str(root),
                "-I", str(REPO_ROOT / "native"), "-c", str(ENGINE_SLOT_SOURCE),
                "-o", str(object_file),
            ], check=True)
            exports = set(re.findall(rb"/EXPORT:([A-Za-z_][A-Za-z_0-9]*)",
                                     object_file.read_bytes()))
            self.assertEqual(exports, {name.encode() for name in ENGINE_SLOT_EXPORTS})

    def test_asr_session_adapter_preserves_both_upstream_apis(self) -> None:
        compiler = shutil.which("c++") or shutil.which("clang++")
        if compiler is None:
            self.skipTest("A C++ compiler is required for ASR adapter validation")
        source = REPO_ROOT / "native/bridge/litert_lm_asr_session_adapter_test.cc"
        with tempfile.TemporaryDirectory() as temp:
            executable = Path(temp) / "asr_adapter_test"
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            str(source), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_production_asr_processing_preserves_legacy_and_omni_lifecycle(self) -> None:
        compiler = shutil.which("c++") or shutil.which("clang++")
        if compiler is None:
            self.skipTest("A C++ compiler is required for ASR lifecycle validation")
        bridge = (REPO_ROOT / "native/bridge/litert_lm_asr_bridge.cc").read_text()
        start = bridge.index("LitertLmAsrStatus\nlitert_lm_asr_session_process_next(")
        end = bridge.index("LitertLmAsrStatus litert_lm_asr_session_reset(", start)
        body = bridge[start:end]
        harness = (REPO_ROOT / "native/bridge/litert_lm_asr_process_test.cc").read_text()
        for omni in (False, True):
            with self.subTest(omni=omni), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source = root / "process_test.cc"
                source.write_text(harness.replace("// PRODUCTION_PROCESS_NEXT", body))
                executable = root / "process_test"
                subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                                f"-DTEST_OMNI_API={int(omni)}", "-I", str(REPO_ROOT / "native"),
                                str(source), "-o", str(executable)], check=True)
                subprocess.run([str(executable)], check=True)

    def test_callback_copy_allocation_failures(self) -> None:
        compiler = shutil.which("cc") or shutil.which("clang")
        if compiler is None:
            self.skipTest("A C compiler is required for bridge validation")
        modes = ((), ("LITERT_LM_STREAM_CHUNK_API",),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API"),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API",
                  "LITERT_LM_C_API_V1"),
                 ("LITERT_LM_STREAM_CHUNK_API", "LITERT_LM_FINISH_REASON_API",
                  "LITERT_LM_C_API_V1", "LITERT_LM_USAGE_API"))
        for defines in modes:
            with self.subTest(defines=defines), tempfile.TemporaryDirectory() as temp:
                executable = Path(temp) / "allocation_test"
                subprocess.run([
                    compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    *(f"-D{define}=1" for define in defines),
                    str(BRIDGE_SOURCE.with_name("litert_lm_bridge_allocation_test.c")),
                    "-o", str(executable),
                ], check=True)
                subprocess.run([str(executable)], check=True)

    def test_legacy_callback_adapter(self) -> None:
        self._compile_and_run(stream_chunk_api=False)

    def test_stream_chunk_callback_adapter(self) -> None:
        self._compile_and_run(stream_chunk_api=True)

    def test_stream_chunk_finish_reason(self) -> None:
        self._compile_and_run(stream_chunk_api=True, finish_reason_api=True)

    def test_in_process_litert_marker(self) -> None:
        self._compile_and_run(stream_chunk_api=True, finish_reason_api=True,
                              in_process_litert=True)

    def test_stream_chunk_usage(self) -> None:
        self._compile_and_run(stream_chunk_api=True, finish_reason_api=True,
                              usage_api=True)

    def test_usage_requires_stream_chunk_api(self) -> None:
        compiler = shutil.which("cc") or shutil.which("clang")
        if compiler is None:
            self.skipTest("A C compiler is required for bridge validation")
        result = subprocess.run(
            [compiler, "-std=c11", "-fsyntax-only",
             "-DLITERT_LM_USAGE_API=1", str(BRIDGE_SOURCE)],
            capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("LITERT_LM_USAGE_API requires LITERT_LM_STREAM_CHUNK_API",
                      result.stderr)

    def test_text_lora_support_requires_qualified_build(self) -> None:
        self._compile_and_run(stream_chunk_api=True, text_lora_supported=True)

    def test_finish_reason_requires_stream_chunk_api(self) -> None:
        compiler = shutil.which("cc") or shutil.which("clang")
        if compiler is None:
            self.skipTest("A C compiler is required for bridge validation")
        result = subprocess.run(
            [compiler, "-std=c11", "-fsyntax-only",
             "-DLITERT_LM_FINISH_REASON_API=1", str(BRIDGE_SOURCE)],
            capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires LITERT_LM_STREAM_CHUNK_API", result.stderr)

    def _compile_and_run(
        self, *, stream_chunk_api: bool, finish_reason_api: bool = False,
        in_process_litert: bool = False, text_lora_supported: bool = False,
        usage_api: bool = False,
    ) -> None:
        compiler = shutil.which("cc") or shutil.which("clang")
        if compiler is None:
            self.skipTest("A C compiler is required for bridge validation")

        with tempfile.TemporaryDirectory(prefix="litert-lm-bridge-test-") as temp:
            executable = Path(temp) / "bridge_test"
            command = [
                compiler,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
            ]
            if stream_chunk_api:
                command.append("-DLITERT_LM_STREAM_CHUNK_API=1")
            if finish_reason_api:
                command.append("-DLITERT_LM_FINISH_REASON_API=1")
            if in_process_litert:
                command.append("-DLITERT_LM_IN_PROCESS_LITERT=1")
            if text_lora_supported:
                command.append("-DLITERT_LM_TEXT_LORA_SUPPORTED=1")
            if usage_api:
                command.append("-DLITERT_LM_USAGE_API=1")
            command.extend(
                [
                    str(BRIDGE_SOURCE),
                    str(BRIDGE_TEST_SOURCE),
                    "-o",
                    str(executable),
                ]
            )
            subprocess.run(command, check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
