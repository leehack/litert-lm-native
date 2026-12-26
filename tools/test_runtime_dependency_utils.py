#!/usr/bin/env python3
from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import runtime_dependency_utils
from litert_lm_symbols import (
    ANDROID_OPENCL_SAMPLER_SYMBOLS,
    ANDROID_WEBGPU_SAMPLER_SYMBOLS,
    APPLE_METAL_SAMPLER_SYMBOLS,
    android_static_gpu_sampler_symbols,
)
from validate_runtime_dependencies import (
    newest_glibc_requirement,
    validate_elf_dependencies,
    validate_macho_dependencies,
)


def write_elf_with_flags(path: Path, flags: int | None) -> None:
    data = bytearray(160)
    data[:16] = b"\x7fELF\x02\x01\x01" + bytes(9)
    struct.pack_into(
        "<HHIQQQIHHHHHH",
        data,
        16,
        3,
        183,
        1,
        0,
        64,
        0,
        0,
        64,
        56,
        1,
        0,
        0,
        0,
    )
    struct.pack_into("<IIQQQQQQ", data, 64, 2, 0, 120, 0, 0, 32, 32, 8)
    if flags is None:
        struct.pack_into("<qQ", data, 120, 0, 0)
    else:
        struct.pack_into(
            "<qQ", data, 120, runtime_dependency_utils.DT_FLAGS_1, flags
        )
        struct.pack_into("<qQ", data, 136, 0, 0)
    path.write_bytes(data)


def write_elf_with_exports(
    path: Path, symbols: list[str], *, imports: tuple[str, ...] = (),
    weak_imports: tuple[str, ...] = (), api: int | None = None,
    version_needs: dict[str, tuple[str, ...]] | None = None,
    symtab: tuple[tuple[str, int, int, int], ...] | None = None,
) -> None:
    strings = bytearray(b"\0")

    def add_string(name: str) -> int:
        offset = len(strings)
        strings.extend(name.encode("utf-8") + b"\0")
        return offset

    dynamic_symbols = bytearray(24)
    for names, binding, section in ((symbols, 1, 1), (imports, 1, 0), (weak_imports, 2, 0)):
        for name in names:
            dynamic_symbols.extend(
                struct.pack("<IBBHQQ", add_string(name), (binding << 4) | 2, 0, section, 0, 0)
            )

    sections = []
    if symtab is not None:
        regular_symbols = bytearray(24)
        for name, binding, kind, section_index in symtab:
            regular_symbols.extend(struct.pack(
                "<IBBHQQ", add_string(name), (binding << 4) | kind, 0, section_index, 0, 0,
            ))
        sections.append((2, regular_symbols, 1, 1, 8, 24))
    if api is not None:
        note = struct.pack("<III8sI", 8, 4, 1, b"Android", api)
        sections.append((7, note, 0, 0, 4, 0))
    if version_needs:
        # Exercise LLD's layout with all Verneed headers followed by Vernaux records.
        headers = bytearray()
        auxiliary = bytearray()
        for index, (soname, versions) in enumerate(version_needs.items()):
            aux_offset = (len(version_needs) - index) * 16 + len(auxiliary)
            next_need = 16 if index + 1 < len(version_needs) else 0
            headers.extend(struct.pack(
                "<HHIII", 1, len(versions), add_string(soname), aux_offset, next_need,
            ))
            for version_index, version in enumerate(versions):
                next_aux = 16 if version_index + 1 < len(versions) else 0
                auxiliary.extend(struct.pack("<IHHII", 0, 0, 2, add_string(version), next_aux))
        sections.append((0x6FFFFFFE, headers + auxiliary, 1, len(version_needs), 4, 0))
    sections = [(3, strings, 0, 0, 1, 0), (11, dynamic_symbols, 1, 1, 8, 24), *sections]

    section_offset = 64
    section_size = 64
    section_count = 1 + len(sections)
    data = bytearray(section_offset + section_size * section_count)
    struct.pack_into(
        "<16sHHIQQQIHHHHHH", data, 0, b"\x7fELF\x02\x01\x01",
        3, 183, 1, 0, 0, section_offset, 0, 64, 0, 0, section_size, section_count, 0,
    )
    for index, (kind, content, link, info, alignment, entry_size) in enumerate(sections, 1):
        data.extend(bytes(-len(data) % alignment))
        struct.pack_into(
            "<IIQQQQIIQQ", data, section_offset + index * section_size,
            0, kind, 0, 0, len(data), len(content), link, info, alignment, entry_size,
        )
        data.extend(content)
    path.write_bytes(data)


class RuntimeDependencyUtilsTest(unittest.TestCase):
    def test_regular_symbol_table_counts_only_defined_functions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "libLiteRtLm.so"
            write_elf_with_exports(
                library, ["dynamic_only"],
                symtab=(
                    ("local_func", 0, 2, 1),
                    ("global_func", 1, 2, 1),
                    ("sampler_pointer", 1, 1, 1),
                    ("imported_func", 1, 2, 0),
                ),
            )
            self.assertEqual(
                runtime_dependency_utils.elf_defined_symtab_functions(library),
                {"local_func", "global_func"},
            )
            write_elf_with_exports(library, ["dynamic_only"])
            self.assertIsNone(runtime_dependency_utils.elf_defined_symtab_functions(library))

    def test_android_dawn_override_must_cover_the_host_imports(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host = root / "bin/android/arm64/libLiteRtLm.so"
            dawn = host.with_name("libwebgpu_dawn.so")
            host.parent.mkdir(parents=True)
            samplers = ANDROID_OPENCL_SAMPLER_SYMBOLS + ANDROID_WEBGPU_SAMPLER_SYMBOLS
            write_elf_with_exports(host, samplers, imports=("wgpuQueueSubmit", "malloc"))
            self.assertEqual(runtime_dependency_utils.elf_exported_symbols(host), set(samplers))
            write_elf_with_exports(dawn, [])
            with (
                patch.dict("os.environ", {"ANDROID_NDK_HOME": ""}),
                patch("validate_runtime_dependencies.elf_has_global_flag", return_value=True),
                patch("validate_runtime_dependencies.validate_elf_symbol_visibility"),
            ):
                with self.assertRaisesRegex(SystemExit, "absent from .*: wgpuQueueSubmit"):
                    validate_elf_dependencies(root, "v0.20.0")
                write_elf_with_exports(dawn, ["wgpuQueueSubmit"])
                self.assertEqual(validate_elf_dependencies(root, "v0.20.0"), 2)

    def test_newest_glibc_requirement_compares_numerically(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "lib.so"
            library.write_bytes(b"\0GLIBC_2.9\0GLIBC_2.39\0GLIBC_2.2.5\0")
            self.assertEqual(newest_glibc_requirement(library), (2, 39))
            library.write_bytes(b"\0")
            self.assertIsNone(newest_glibc_requirement(library))

    def test_linux_library_above_glibc_floor_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = root / "bin" / "linux" / "x64" / "libLiteRtLm.so"
            library.parent.mkdir(parents=True)
            write_elf_with_flags(library, None)
            library.write_bytes(library.read_bytes() + b"\0GLIBC_2.43\0")
            with self.assertRaisesRegex(SystemExit, "requires glibc 2.43"):
                validate_elf_dependencies(root, "v0.18.0")
            library.write_bytes(library.read_bytes().replace(b"GLIBC_2.43", b"GLIBC_2.39"))
            self.assertEqual(validate_elf_dependencies(root, "v0.18.0"), 1)

    def test_elf_has_global_flag(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "libLiteRtLm.so"
            write_elf_with_flags(library, runtime_dependency_utils.DF_1_GLOBAL)
            self.assertTrue(runtime_dependency_utils.elf_has_global_flag(library))

    def test_elf_without_global_flag(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "libLiteRtLm.so"
            write_elf_with_flags(library, 0)
            self.assertFalse(runtime_dependency_utils.elf_has_global_flag(library))

    def test_non_elf_does_not_have_global_flag(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "not-elf.so"
            library.write_bytes(b"not an ELF")
            self.assertFalse(runtime_dependency_utils.elf_has_global_flag(library))

    def test_elf_exported_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "libSampler.so"
            write_elf_with_exports(library, ["Sampler_Create", "Sampler_Destroy"])

            self.assertEqual(
                runtime_dependency_utils.elf_exported_symbols(library),
                {"Sampler_Create", "Sampler_Destroy"},
            )

    def test_non_elf_has_no_exported_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "not-elf.so"
            library.write_bytes(b"not an ELF")

            self.assertEqual(
                runtime_dependency_utils.elf_exported_symbols(library),
                set(),
            )

    def test_android_opencl_sampler_requires_complete_plugin_api(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = (
                root
                / "bin"
                / "android"
                / "arm64"
                / "libLiteRtTopKOpenClSampler.so"
            )
            library.parent.mkdir(parents=True)
            write_elf_with_exports(library, ANDROID_OPENCL_SAMPLER_SYMBOLS[:-1])

            with self.assertRaisesRegex(
                SystemExit,
                "LiteRtTopKOpenClSampler_SetInferenceFuncAndInputTensors",
            ):
                validate_elf_dependencies(root, "v0.18.0")

    def test_android_opencl_sampler_accepts_complete_plugin_api(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = (
                root
                / "bin"
                / "android"
                / "x64"
                / "libLiteRtTopKOpenClSampler.so"
            )
            library.parent.mkdir(parents=True)
            write_elf_with_exports(library, ANDROID_OPENCL_SAMPLER_SYMBOLS)

            self.assertEqual(validate_elf_dependencies(root, "v0.18.0"), 1)

    def test_android_v019_runtime_requires_both_linked_gpu_samplers(self) -> None:
        # sampler_factory.cc resolves the same seven functions for each family.
        self.assertEqual(
            ANDROID_WEBGPU_SAMPLER_SYMBOLS,
            [symbol.replace("OpenCl", "WebGpu") for symbol in ANDROID_OPENCL_SAMPLER_SYMBOLS],
        )
        self.assertEqual(android_static_gpu_sampler_symbols("v0.18.1"), [])
        both = ANDROID_OPENCL_SAMPLER_SYMBOLS + ANDROID_WEBGPU_SAMPLER_SYMBOLS
        for tag in ("v0.19.0", "v0.19.1", "v0.20.0"):
            self.assertEqual(android_static_gpu_sampler_symbols(tag), both)
        # The published v0.19.1-4 shape: OpenCL functions plus the WebGPU
        # function pointers sampler_factory.cc always defines.
        published = ANDROID_OPENCL_SAMPLER_SYMBOLS + [
            f"{symbol}_Static" for symbol in ANDROID_WEBGPU_SAMPLER_SYMBOLS
        ]
        for arch in ("arm64", "x64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                library = root / "bin" / "android" / arch / "libLiteRtLm.so"
                library.parent.mkdir(parents=True)
                write_elf_with_exports(library, published)
                with self.assertRaises(SystemExit) as raised:
                    validate_elf_dependencies(root, "v0.19.1")
                message = str(raised.exception)
                for symbol in ANDROID_WEBGPU_SAMPLER_SYMBOLS:
                    self.assertRegex(message, rf"{symbol}\b")
                self.assertNotIn("LiteRtTopKOpenClSampler", message)
                write_elf_with_exports(library, both)
                with self.assertRaises(SystemExit) as raised:
                    validate_elf_dependencies(root, "v0.19.1")
                self.assertNotIn("Sampler", str(raised.exception))
                write_elf_with_exports(library, ANDROID_WEBGPU_SAMPLER_SYMBOLS)
                with self.assertRaisesRegex(SystemExit, "LiteRtTopKOpenClSampler_Create"):
                    validate_elf_dependencies(root, "v0.19.1")
                write_elf_with_exports(library, published)
                with self.assertRaises(SystemExit) as raised:
                    validate_elf_dependencies(root, "v0.18.1")
                self.assertNotIn("Sampler", str(raised.exception))

    def test_ios_metal_sampler_requires_complete_plugin_api(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            library = (
                root
                / "bin"
                / "ios"
                / "arm64"
                / "LiteRtTopKMetalSampler.framework"
                / "LiteRtTopKMetalSampler"
            )
            library.parent.mkdir(parents=True)
            library.write_bytes(b"macho")
            with patch("validate_runtime_dependencies.shutil.which", return_value="nm"), \
                 patch("validate_runtime_dependencies.validate_framework_metadata"):
                with patch(
                    "validate_runtime_dependencies.macho_needed_libraries",
                    return_value=[],
                ):
                    with patch(
                        "validate_runtime_dependencies.unresolved_provider_symbols",
                        return_value={},
                    ):
                        with patch(
                            "validate_runtime_dependencies.macho_exported_symbols",
                            return_value=set(APPLE_METAL_SAMPLER_SYMBOLS[:-1]),
                        ):
                            with self.assertRaisesRegex(
                                SystemExit,
                                "LiteRtTopKMetalSampler_SetInferenceFuncAndInputTensors",
                            ):
                                validate_macho_dependencies(root)


if __name__ == "__main__":
    unittest.main()
