from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_upstream_runtime as builder
from android_api_floor import ANDROID_NDK_TRIPLE, validate_android_api_floor
from runtime_dependency_utils import (
    elf_android_api_level,
    elf_exported_symbols,
    elf_global_imported_symbols,
    elf_imported_symbols,
    elf_version_needs,
)
from test_runtime_dependency_utils import write_elf_with_exports
from validate_runtime_dependencies import validate_elf_dependencies


class AndroidApiFloorTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root / "libLiteRtLm.so"

    def test_android_note(self) -> None:
        for api in (23, 28, 31, None):
            with self.subTest(api=api):
                write_elf_with_exports(self.library, [], api=api)
                self.assertEqual(elf_android_api_level(self.library), api)
                if api == 31:
                    with self.assertRaisesRegex(RuntimeError, "API 31 > 28"):
                        validate_android_api_floor(self.library)
                elif api is None:
                    with self.assertRaisesRegex(RuntimeError, r"missing \.note\.android\.ident"):
                        validate_android_api_floor(self.library)
                    validate_android_api_floor(self.library, require_note=False)
                else:
                    validate_android_api_floor(self.library)

    def test_bionic_version_needs(self) -> None:
        needs = {
            "libc.so": ("LIBC", "LIBC_N", "LIBC_O", "LIBC_P"),
            "libm.so": ("LIBC",),
            "libdl.so": ("LIBC",),
            "libbundled.so": ("BUNDLED_1",),
        }
        write_elf_with_exports(self.library, [], api=28, version_needs=needs)
        self.assertEqual(elf_version_needs(self.library), {k: set(v) for k, v in needs.items()})
        validate_android_api_floor(self.library)
        for soname, version in (
            ("libc.so", "LIBC_R"), ("libc.so", "LIBC_PRIVATE"),
            ("libm.so", "LIBC_Q"), ("libdl.so", "LIBC_S"),
        ):
            with self.subTest(soname=soname, version=version):
                invalid = {**needs, soname: (*needs[soname], version)}
                write_elf_with_exports(self.library, [], api=28, version_needs=invalid)
                with self.assertRaisesRegex(RuntimeError, rf"{soname}.*{version}"):
                    validate_android_api_floor(self.library)

    def test_unwinder_must_remain_private(self) -> None:
        for imported, exported, label in (
            (("_Unwind_Resume",), [], "undefined"),
            ((), ["_Unwind_Resume"], "exported"),
        ):
            with self.subTest(label=label):
                write_elf_with_exports(self.library, exported, imports=imported, api=28)
                with self.assertRaisesRegex(RuntimeError, rf"{label} unwinder.*_Unwind_Resume"):
                    validate_android_api_floor(self.library)

    def test_strong_imports_need_api_28_or_bundled_exports(self) -> None:
        stubs = self.root / "toolchains/llvm/prebuilt/test/sysroot/usr/lib/aarch64-linux-android/28"
        stubs.mkdir(parents=True)
        write_elf_with_exports(stubs / "libandroid.so", ["AHardwareBuffer_allocate"])
        write_elf_with_exports(self.root / "libbundled.so", ["bundled_function"])
        imports = ("AHardwareBuffer_allocate", "bundled_function")
        kwargs = {"api": 28, "weak_imports": ("copy_file_range",)}
        with patch("android_api_floor.elf_needed_libraries", return_value=["libandroid.so", "libbundled.so"]):
            write_elf_with_exports(self.library, [], imports=imports, **kwargs)
            self.assertEqual(elf_global_imported_symbols(self.library), set(imports))
            self.assertIn("copy_file_range", elf_imported_symbols(self.library))
            validate_android_api_floor(self.library, arch="arm64", ndk_home=self.root)
            write_elf_with_exports(
                self.library, [], imports=(*imports, "AHardwareBuffer_isSupported"), **kwargs,
            )
            with self.assertRaisesRegex(RuntimeError, "unresolved.*AHardwareBuffer_isSupported"):
                validate_android_api_floor(self.library, arch="arm64", ndk_home=self.root)

    def test_build_routes_reject_incompatible_runtime_before_staging(self) -> None:
        write_elf_with_exports(self.library, [], api=31)
        stubs = self.root / "toolchains/llvm/prebuilt/test/sysroot/usr/lib/aarch64-linux-android/28"
        stubs.mkdir(parents=True)
        for prepared in (False, True):
            args = ["build_upstream_runtime.py", "--upstream-tag", "v0.21.0",
                    "--platform", "android", "--arch", "arm64"]
            if prepared:
                args += ["--source-root", str(self.root)]
            with (
                self.subTest(prepared=prepared),
                patch("sys.argv", args),
                patch.dict(os.environ, {"ANDROID_NDK_HOME": str(self.root)}),
                patch.object(builder, "download_upstream", return_value=self.root),
                patch.object(builder, "build_runtime", return_value=self.library),
                patch.object(builder, "validate_source_c_api_exports"),
                patch.object(builder, "validate_exported_symbols"),
                patch.object(builder, "validate_android_global_visibility"),
                patch.object(builder, "validate_elf_symbol_visibility"),
                patch.object(builder, "stage_runtime") as stage,
            ):
                with self.assertRaisesRegex(RuntimeError, "API 31 > 28"):
                    builder.main()
                stage.assert_not_called()


class AndroidApiFloorLinkerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ndk_home = os.environ.get("ANDROID_NDK_HOME")
        compilers = sorted(Path(ndk_home).glob("toolchains/llvm/prebuilt/*/bin/clang++")) if ndk_home else []
        if len(compilers) != 1:
            if os.environ.get("ANDROID_API_FLOOR_REQUIRE_NDK") == "1":
                raise RuntimeError("Android API floor linker tests require ANDROID_NDK_HOME")
            raise unittest.SkipTest("Set ANDROID_NDK_HOME to run Android API floor linker tests")
        cls.compiler = compilers[0]

    def test_linker_outputs_at_api_31_and_28(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "fixture.cc"
            source.write_text("""#include <android/hardware_buffer.h>
#include <chrono>
#include <condition_variable>
#include <mutex>

extern "C" void wait_for_signal(std::mutex& mutex, std::condition_variable& cv) {
    std::unique_lock<std::mutex> lock(mutex);
    cv.wait_for(lock, std::chrono::milliseconds(1));
    throw 1;
}

#if __ANDROID_API__ >= 29
extern "C" int buffer_supported(const AHardwareBuffer_Desc* desc) {
    return AHardwareBuffer_isSupported(desc);
}
#endif
""")
            for arch, triple in ANDROID_NDK_TRIPLE.items():
                for api in (31, 28):
                    with self.subTest(arch=arch, api=api):
                        candidate = root / str(api) / arch
                        output = candidate / "bin/android" / arch / "libApiFloor.so"
                        output.parent.mkdir(parents=True)
                        subprocess.run([
                            str(self.compiler), f"--target={triple}{api}", "-shared", "-fPIC",
                            "-static-libstdc++", "-Wl,--exclude-libs,libunwind.a",
                            "-Wl,-z,max-page-size=16384", "-Wl,-z,global",
                            # rules_android_ndk adds libc before Clang's implicit libunwind.
                            str(source), "-lc", "-landroid", "-o", str(output),
                        ], check=True)
                        self.assertEqual(elf_android_api_level(output), api)
                        versions = elf_version_needs(output).get("libc.so", set())
                        imports = elf_imported_symbols(output)
                        if api == 31:
                            self.assertIn("LIBC_R", versions)
                            self.assertIn("_Unwind_Resume", imports)
                            self.assertIn("AHardwareBuffer_isSupported", imports)
                            with self.assertRaisesRegex(SystemExit, "API 31 > 28"):
                                validate_elf_dependencies(candidate, "v0.21.0")
                        else:
                            self.assertFalse({"LIBC_Q", "LIBC_R"} & versions)
                            self.assertFalse(any(
                                symbol.startswith("_Unwind_")
                                for symbol in imports | elf_exported_symbols(output)
                            ))
                            self.assertEqual(validate_elf_dependencies(candidate, "v0.21.0"), 1)


if __name__ == "__main__":
    unittest.main()
