from __future__ import annotations

import struct
from pathlib import Path

from runtime_dependency_utils import (
    elf_android_api_level,
    elf_exported_symbols,
    elf_global_imported_symbols,
    elf_imported_symbols,
    elf_needed_libraries,
    elf_version_needs,
    is_system_needed,
)

ANDROID_MAX_API_LEVEL = 28
ANDROID_API_28_BIONIC_VERSIONS = frozenset({"LIBC", "LIBC_N", "LIBC_O", "LIBC_P"})
ANDROID_BIONIC_LIBRARIES = frozenset({"libc.so", "libm.so", "libdl.so"})
ANDROID_NDK_TRIPLE = {"arm64": "aarch64-linux-android", "x64": "x86_64-linux-android"}


def _ndk_stubs(ndk_home: str | Path, arch: str | None) -> Path:
    if arch not in ANDROID_NDK_TRIPLE:
        raise RuntimeError(f"Unsupported Android architecture for NDK validation: {arch!r}")
    triple = ANDROID_NDK_TRIPLE[arch]
    relative = f"*/sysroot/usr/lib/{triple}/{ANDROID_MAX_API_LEVEL}"
    stubs = [
        path for path in (Path(ndk_home) / "toolchains/llvm/prebuilt").glob(relative)
        if path.is_dir()
    ]
    if len(stubs) != 1:
        raise RuntimeError(
            f"Expected one Android API {ANDROID_MAX_API_LEVEL} NDK stub directory "
            f"for {triple} under {ndk_home}, found {len(stubs)}"
        )
    return stubs[0]


def validate_android_api_floor(
    library: Path, *, arch: str | None = None,
    ndk_home: str | Path | None = None, require_note: bool = True,
) -> None:
    errors = []
    try:
        api = elf_android_api_level(library)
        if api is None and require_note:
            errors.append("missing .note.android.ident")
        elif api is not None and api > ANDROID_MAX_API_LEVEL:
            errors.append(f".note.android.ident API {api} > {ANDROID_MAX_API_LEVEL}")

        for soname, versions in elf_version_needs(library).items():
            if soname in ANDROID_BIONIC_LIBRARIES:
                unsupported = sorted(versions - ANDROID_API_28_BIONIC_VERSIONS)
                if unsupported:
                    errors.append(f"{soname} requires unsupported versions: {', '.join(unsupported)}")

        for label, symbols in (
            ("undefined", elf_imported_symbols(library)),
            ("exported", elf_exported_symbols(library)),
        ):
            unwind = sorted(name for name in symbols if name.startswith("_Unwind_"))
            if unwind:
                errors.append(f"{label} unwinder symbols: {', '.join(unwind)}")

        if ndk_home:
            stubs = _ndk_stubs(ndk_home, arch)
            exports = set()
            for needed in elf_needed_libraries(library):
                system = is_system_needed("android", needed)
                provider = (stubs if system else library.parent) / needed
                if provider.is_file():
                    exports.update(elf_exported_symbols(provider))
                else:
                    kind = "NDK stub" if system else "bundled dependency"
                    errors.append(f"missing {kind} for DT_NEEDED {needed}")
            missing = sorted(elf_global_imported_symbols(library) - exports)
            if missing:
                errors.append(
                    f"strong imports unresolved by API {ANDROID_MAX_API_LEVEL} "
                    f"NDK stubs and bundled DT_NEEDED libraries: {', '.join(missing)}"
                )
    except (OSError, ValueError, struct.error) as error:
        raise RuntimeError(f"{library}: invalid Android ELF: {error}") from error
    if errors:
        raise RuntimeError(f"{library}: " + "; ".join(errors))
