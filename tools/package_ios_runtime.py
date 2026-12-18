#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import plistlib
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from ios_framework_metadata import framework_minimum_os, validate_framework_metadata
from ios_runtime_policy import (
    fst_provider_removed, provider_free_ios, reject_provider_files, validate_ios_directory,
)
from litert_lm_symbols import (
    APPLE_METAL_ACCELERATOR_LIBRARY,
    APPLE_STATIC_GPU_ACCELERATOR_SYMBOLS,
    has_prebuilt_apple_metal_accelerator,
    has_prebuilt_topk_samplers,
    BRIDGE_SYMBOLS,
    has_asr_bridge,
    required_bridge_symbols,
    required_c_api_symbols,
    uses_stream_chunk_api,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"
DIST_OFFICIAL_DIR = REPO_ROOT / "dist" / "official"
BRIDGE_SOURCE = REPO_ROOT / "native" / "bridge" / "litert_lm_bridge.c"
DEFAULT_IOS_MINIMUM_OS = "15.0"

SOURCE_BUILT_LIBRARY = "libLiteRtLm.dylib"
LITERTLM_INSTALL_NAME = "@rpath/LiteRtLm.framework/LiteRtLm"
CLITERTLM_INSTALL_NAME = "@rpath/CLiteRTLM.framework/CLiteRTLM"
LITERTLM_REEXPORT_NAME = LITERTLM_INSTALL_NAME.encode("ascii")
CLITERTLM_REEXPORT_NAME = CLITERTLM_INSTALL_NAME.encode("ascii")
IOS_GPU_SYMBOLS = (
    b"LiteRtAcceleratorImpl",
    b"LiteRtTopKMetalSampler_Create_Static",
    b"LiteRtTopKMetalSampler_SampleToIdAndScoreBuffer_Static",
)
def ios_dlopen_dependencies(upstream_tag: str) -> tuple[str, ...]:
    if not has_prebuilt_apple_metal_accelerator(upstream_tag):
        return ()
    if has_prebuilt_topk_samplers(upstream_tag):
        return (APPLE_METAL_ACCELERATOR_LIBRARY, "libLiteRtTopKMetalSampler.dylib")
    return (APPLE_METAL_ACCELERATOR_LIBRARY,)
EXPECTED_OFFICIAL_ARCHIVE_SHA256 = {
    "v0.14.0": "dddac2f6713ed65eaf01c18e115d9fec22184adf575cc7856a21387e8ba937e1",
}

IOS_ARCH_ORDER = {"arm64": 0, "arm64-sim": 1, "x64-sim": 2}
REQUIRED_IOS_ARCHES = {"arm64", "arm64-sim"}
XCFRAMEWORK_ARCH_TO_RUNTIME_ARCH = {
    "arm64": "arm64",
    "x86_64": "x64",
}


def run(command: list[str]) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, check=True)


def module_name_for_dylib(path: Path) -> str:
    stem = path.name
    if stem.startswith("lib"):
        stem = stem[3:]
    if stem.endswith(".dylib"):
        stem = stem[:-6]
    parts = re.split(r"[^A-Za-z0-9]+", stem)
    return "".join(part[:1].upper() + part[1:] for part in parts if part)


def framework_install_name(module_name: str) -> str:
    return f"@rpath/{module_name}.framework/{module_name}"


def macho_needed_libraries(path: Path) -> list[str]:
    result = subprocess.run(
        ["otool", "-L", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    libraries: list[str] = []
    for line in result.stdout.splitlines()[1:]:
        stripped = line.strip()
        if not stripped:
            continue
        libraries.append(stripped.split(" ", 1)[0])
    return libraries


def is_system_macho_needed(install_name: str) -> bool:
    return (
        install_name.startswith("/System/Library/")
        or install_name.startswith("/usr/lib/")
        or install_name == Path(install_name).name
    )


def validate_bridge_symbols(output: Path, reexport_name: bytes | None) -> None:
    data = output.read_bytes()
    missing = [
        symbol.decode("ascii")
        for symbol in BRIDGE_SYMBOLS
        if symbol not in data
    ]
    if missing:
        raise RuntimeError(
            f"{output} does not contain required LiteRtLmBridge symbols: "
            + ", ".join(missing)
        )
    if reexport_name is not None and reexport_name not in data:
        raise RuntimeError(
            f"{output} does not re-export "
            f"{reexport_name.decode('ascii')}"
        )
    print(f"Validated LiteRtLmBridge wrapper symbols in {output}", flush=True)


def validate_reexport_symbols(output: Path, reexport_name: bytes) -> None:
    data = output.read_bytes()
    if reexport_name not in data:
        raise RuntimeError(
            f"{output} does not re-export {reexport_name.decode('ascii')}"
        )
    print(f"Validated re-export wrapper in {output}", flush=True)


def validate_upstream_symbols(output: Path, upstream_tag: str) -> None:
    data = output.read_bytes()
    missing = [
        symbol.decode("ascii")
        for symbol in required_c_api_symbols(upstream_tag)
        if symbol not in data
    ]
    if missing:
        raise RuntimeError(
            f"{output} does not contain required LiteRT-LM C API symbols: "
            + ", ".join(missing)
        )
    missing_gpu_symbols = [
        symbol.decode("ascii") for symbol in IOS_GPU_SYMBOLS if symbol not in data
    ]
    if missing_gpu_symbols:
        raise RuntimeError(
            f"{output} does not contain required iOS Metal symbols: "
            + ", ".join(missing_gpu_symbols)
        )
    print(f"Validated upstream LiteRT-LM C API symbols in {output}", flush=True)


def validate_source_built_symbols(output: Path, upstream_tag: str) -> None:
    data = output.read_bytes()
    required_symbols = (
        required_c_api_symbols(upstream_tag)
        + required_bridge_symbols(upstream_tag)
    )
    if not has_prebuilt_apple_metal_accelerator(upstream_tag):
        required_symbols.append(APPLE_STATIC_GPU_ACCELERATOR_SYMBOLS["ios"])
    missing = [
        symbol.decode("ascii")
        for symbol in required_symbols
        if symbol not in data
    ]
    if missing:
        raise RuntimeError(
            f"{output} does not contain required LiteRT-LM/bridge symbols: "
            + ", ".join(missing)
        )
    print(f"Validated source-built LiteRtLm symbols in {output}", flush=True)


def validate_official_archive_checksum(archive: Path, upstream_tag: str) -> None:
    expected = EXPECTED_OFFICIAL_ARCHIVE_SHA256.get(upstream_tag)
    if expected is None:
        return
    digest = hashlib.sha256()
    with archive.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual != expected:
        raise RuntimeError(
            f"Official iOS XCFramework checksum mismatch for {upstream_tag}: "
            f"expected {expected}, got {actual}"
        )


def discover_ios_slices(extracted_root: Path) -> list[dict]:
    xcframework_root = extracted_root / "CLiteRTLM.xcframework"
    info_plist = xcframework_root / "Info.plist"
    if not info_plist.is_file():
        raise RuntimeError(f"Missing CLiteRTLM.xcframework Info.plist: {info_plist}")

    metadata = plistlib.loads(info_plist.read_bytes())
    specs: list[dict] = []
    for library in metadata.get("AvailableLibraries", []):
        if library.get("SupportedPlatform") != "ios":
            continue
        library_identifier = library.get("LibraryIdentifier")
        library_path = library.get("LibraryPath")
        if not library_identifier or not library_path:
            continue

        source_framework_dir = xcframework_root / library_identifier / library_path
        source = source_framework_dir / "CLiteRTLM"
        source_arches = library.get("SupportedArchitectures", [])
        variant = library.get("SupportedPlatformVariant")
        if variant not in (None, "simulator"):
            continue
        for source_arch in source_arches:
            runtime_arch = XCFRAMEWORK_ARCH_TO_RUNTIME_ARCH.get(source_arch)
            if runtime_arch is None:
                continue
            if variant is None and runtime_arch != "arm64":
                continue
            arch = f"{runtime_arch}-sim" if variant == "simulator" else runtime_arch
            specs.append(
                {
                    "arch": arch,
                    "framework_binary": source,
                    "thin_arch": source_arch if len(source_arches) > 1 else None,
                    "sdk": (
                        "iphonesimulator"
                        if variant == "simulator"
                        else "iphoneos"
                    ),
                    "target_arch": source_arch,
                }
            )

    found = {spec["arch"] for spec in specs}
    missing = sorted(REQUIRED_IOS_ARCHES - found)
    if missing:
        raise RuntimeError(
            "Missing required CLiteRTLM iOS slices: " + ", ".join(missing)
        )
    return sorted(specs, key=lambda spec: IOS_ARCH_ORDER.get(spec["arch"], 99))


def write_framework_info_plist(
    framework_dir: Path,
    *,
    executable: str,
    bundle_identifier: str,
    supported_platform: str,
) -> None:
    plist = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": executable,
        "CFBundleIdentifier": bundle_identifier,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": executable,
        "CFBundlePackageType": "FMWK",
        "CFBundleShortVersionString": "1.0",
        "CFBundleSupportedPlatforms": [supported_platform],
        "CFBundleVersion": "1",
        "MinimumOSVersion": framework_minimum_os(
            framework_dir / executable, supported_platform, DEFAULT_IOS_MINIMUM_OS
        ),
    }
    with (framework_dir / "Info.plist").open("wb") as file:
        plistlib.dump(plist, file)
    validate_framework_metadata(framework_dir, supported_platform)


def copy_framework_info_plist(
    source_framework_dir: Path,
    target_framework_dir: Path,
) -> None:
    source_plist = source_framework_dir / "Info.plist"
    if not source_plist.is_file():
        raise RuntimeError(f"Missing framework Info.plist: {source_plist}")
    shutil.copy2(source_plist, target_framework_dir / "Info.plist")
    metadata = plistlib.loads(source_plist.read_bytes())
    platforms = metadata.get("CFBundleSupportedPlatforms")
    if platforms not in (["iPhoneOS"], ["iPhoneSimulator"]):
        raise RuntimeError(f"Invalid upstream iOS framework platform: {source_plist}")
    validate_framework_metadata(target_framework_dir, platforms[0])


def copy_framework_executable(source: Path, destination: Path) -> None:
    """Copies a framework binary with Xcode-strip-compatible permissions."""
    shutil.copy2(source, destination)
    destination.chmod(0o755)


def min_version_flag(sdk: str) -> str:
    if sdk == "iphoneos":
        return f"-miphoneos-version-min={DEFAULT_IOS_MINIMUM_OS}"
    return f"-mios-simulator-version-min={DEFAULT_IOS_MINIMUM_OS}"


def build_wrapper(
    spec: dict,
    framework_dir: Path,
    upstream: Path,
    upstream_tag: str,
) -> Path:
    output = framework_dir / "LiteRtLm"
    compile_defines = []
    if uses_stream_chunk_api(upstream_tag):
        compile_defines.append("-DLITERT_LM_STREAM_CHUNK_API=1")
    command = [
        "xcrun",
        "--sdk",
        spec["sdk"],
        "clang",
        "-dynamiclib",
        "-O2",
        "-std=c11",
        "-fvisibility=hidden",
        "-arch",
        spec["target_arch"],
        min_version_flag(spec["sdk"]),
        "-install_name",
        LITERTLM_INSTALL_NAME,
        "-Wl,-reexport_library," + str(upstream),
        *compile_defines,
        "-o",
        str(output),
        str(BRIDGE_SOURCE),
    ]
    run(command)
    validate_bridge_symbols(output, CLITERTLM_REEXPORT_NAME)
    return output


def build_reexport_wrapper(
    spec: dict,
    framework_dir: Path,
    module_name: str,
    install_name: str,
    reexported: Path,
) -> Path:
    output = framework_dir / module_name
    run([
        "xcrun",
        "--sdk",
        spec["sdk"],
        "clang",
        "-dynamiclib",
        "-O2",
        "-std=c11",
        "-fvisibility=hidden",
        "-arch",
        spec["target_arch"],
        min_version_flag(spec["sdk"]),
        "-install_name",
        install_name,
        "-Wl,-reexport_library," + str(reexported),
        "-o",
        str(output),
        "-x",
        "c",
        "/dev/null",
    ])
    return output


def clean_staged_frameworks(target_dir: Path) -> None:
    for framework_dir in target_dir.glob("*.framework"):
        if framework_dir.is_dir():
            shutil.rmtree(framework_dir)


def stage_slice(spec: dict, clean: bool, upstream_tag: str) -> Path:
    arch = spec["arch"]
    source = spec["framework_binary"]
    if not source.is_file():
        raise RuntimeError(f"Missing CLiteRTLM framework binary: {source}")

    target_dir = BIN_DIR / "ios" / arch
    target_dir.mkdir(parents=True, exist_ok=True)
    reject_provider_files(target_dir, upstream_tag)
    if clean:
        clean_staged_frameworks(target_dir)
    if provider_free_ios(upstream_tag):
        validate_ios_directory(target_dir, remove_unused_provider=not fst_provider_removed(upstream_tag))
    supported_platform = (
        "iPhoneOS" if spec["sdk"] == "iphoneos" else "iPhoneSimulator"
    )

    upstream_framework_dir = target_dir / "CLiteRTLM.framework"
    upstream_framework_dir.mkdir(parents=True, exist_ok=True)
    upstream = upstream_framework_dir / "CLiteRTLM"
    thin_arch = spec["thin_arch"]
    if thin_arch:
        run(["lipo", str(source), "-thin", thin_arch, "-output", str(upstream)])
        upstream.chmod(0o755)
    else:
        copy_framework_executable(source, upstream)

    run([
        "install_name_tool",
        "-id",
        CLITERTLM_INSTALL_NAME,
        str(upstream),
    ])
    validate_upstream_symbols(upstream, upstream_tag)
    copy_framework_info_plist(source.parent, upstream_framework_dir)

    wrapper_framework_dir = target_dir / "LiteRtLm.framework"
    wrapper_framework_dir.mkdir(parents=True, exist_ok=True)
    output = build_wrapper(
        spec,
        wrapper_framework_dir,
        upstream,
        upstream_tag,
    )

    write_framework_info_plist(
        wrapper_framework_dir,
        executable="LiteRtLm",
        bundle_identifier="dev.leehack.litertlm.native.LiteRtLm",
        supported_platform=supported_platform,
    )
    print(f"Staged {output}", flush=True)
    print(f"Staged {upstream}", flush=True)
    return output


def discover_source_built_ios_slices() -> list[dict]:
    specs: list[dict] = []
    for arch in IOS_ARCH_ORDER:
        source = BIN_DIR / "ios" / arch / SOURCE_BUILT_LIBRARY
        if not source.is_file():
            continue
        simulator = arch.endswith("-sim")
        target_arch = "x86_64" if arch == "x64-sim" else "arm64"
        specs.append(
            {
                "arch": arch,
                "framework_binary": source,
                "sdk": "iphonesimulator" if simulator else "iphoneos",
                "target_arch": target_arch,
            }
        )

    found = {spec["arch"] for spec in specs}
    missing = sorted(REQUIRED_IOS_ARCHES - found)
    if missing:
        raise RuntimeError(
            "Missing source-built LiteRtLm iOS slices: " + ", ".join(missing)
        )
    return sorted(specs, key=lambda spec: IOS_ARCH_ORDER.get(spec["arch"], 99))


def stage_source_built_slice(spec: dict, clean: bool, upstream_tag: str) -> Path:
    arch = spec["arch"]
    source = spec["framework_binary"]
    target_dir = BIN_DIR / "ios" / arch
    reject_provider_files(target_dir, upstream_tag)
    if clean:
        clean_staged_frameworks(target_dir)
    if provider_free_ios(upstream_tag):
        validate_ios_directory(target_dir, remove_unused_provider=not fst_provider_removed(upstream_tag))
    supported_platform = (
        "iPhoneOS" if spec["sdk"] == "iphoneos" else "iPhoneSimulator"
    )

    litertlm_framework_dir = target_dir / "LiteRtLm.framework"
    litertlm_framework_dir.mkdir(parents=True, exist_ok=True)
    litertlm = litertlm_framework_dir / "LiteRtLm"
    copy_framework_executable(source, litertlm)
    run(["install_name_tool", "-id", LITERTLM_INSTALL_NAME, str(litertlm)])
    stage_source_built_dependency_frameworks(spec, target_dir, litertlm, upstream_tag)
    validate_source_built_symbols(litertlm, upstream_tag)
    write_framework_info_plist(
        litertlm_framework_dir,
        executable="LiteRtLm",
        bundle_identifier="dev.leehack.litertlm.native.LiteRtLm",
        supported_platform=supported_platform,
    )

    clitertlm_framework_dir = target_dir / "CLiteRTLM.framework"
    clitertlm_framework_dir.mkdir(parents=True, exist_ok=True)
    clitertlm = build_reexport_wrapper(
        spec,
        clitertlm_framework_dir,
        "CLiteRTLM",
        CLITERTLM_INSTALL_NAME,
        litertlm,
    )
    validate_reexport_symbols(clitertlm, LITERTLM_REEXPORT_NAME)
    write_framework_info_plist(
        clitertlm_framework_dir,
        executable="CLiteRTLM",
        bundle_identifier="dev.leehack.litertlm.native.CLiteRTLM",
        supported_platform=supported_platform,
    )

    if provider_free_ios(upstream_tag):
        validate_ios_directory(target_dir)
    print(f"Staged {litertlm}", flush=True)
    print(f"Staged {clitertlm}", flush=True)
    return litertlm


def stage_source_built_dependency_frameworks(
    spec: dict,
    target_dir: Path,
    litertlm: Path,
    upstream_tag: str,
) -> None:
    staged_library_names: set[str] = set()
    for install_name in macho_needed_libraries(litertlm):
        if is_system_macho_needed(install_name):
            continue
        library_name = Path(install_name).name
        if install_name == LITERTLM_INSTALL_NAME or library_name == SOURCE_BUILT_LIBRARY:
            continue
        source = target_dir / library_name
        if not source.is_file():
            raise RuntimeError(
                f"{litertlm} depends on {install_name}, but {source} is missing"
            )
        stage_dependency_framework(spec, target_dir, source)
        staged_library_names.add(library_name)
        dependency_install_name = framework_install_name(
            module_name_for_dylib(source)
        )
        run(
            [
                "install_name_tool",
                "-change",
                install_name,
                dependency_install_name,
                str(litertlm),
            ]
        )

    for library_name in ios_dlopen_dependencies(upstream_tag):
        if library_name in staged_library_names:
            continue
        source = target_dir / library_name
        if not source.is_file():
            raise RuntimeError(
                f"Missing required iOS GPU runtime dependency: {source}"
            )
        stage_dependency_framework(spec, target_dir, source)


def stage_dependency_framework(spec: dict, target_dir: Path, source: Path) -> None:
    module_name = module_name_for_dylib(source)
    framework_dir = target_dir / f"{module_name}.framework"
    framework_dir.mkdir(parents=True, exist_ok=True)
    binary = framework_dir / module_name
    copy_framework_executable(source, binary)
    dependency_install_name = framework_install_name(module_name)
    run(["install_name_tool", "-id", dependency_install_name, str(binary)])
    write_framework_info_plist(
        framework_dir,
        executable=module_name,
        bundle_identifier=f"dev.leehack.litertlm.native.{module_name}",
        supported_platform=(
            "iPhoneOS" if spec["sdk"] == "iphoneos" else "iPhoneSimulator"
        ),
    )
    print(f"Staged {binary}", flush=True)


def package_ios_runtime(
    archive: Path,
    clean: bool,
    upstream_tag: str,
    require_official: bool = False,
) -> list[Path]:
    if has_asr_bridge(upstream_tag):
        print(
            "Using source-built iOS runtimes so the v0.16+ ASR bridge and "
            "upstream ASR implementation remain in the packaged binary.",
            flush=True,
        )
        return [
            stage_source_built_slice(
                spec, clean=clean, upstream_tag=upstream_tag
            )
            for spec in discover_source_built_ios_slices()
        ]

    official_required = (
        require_official or upstream_tag in EXPECTED_OFFICIAL_ARCHIVE_SHA256
    )
    if not archive.is_file():
        if official_required:
            raise RuntimeError(
                "Missing required official upstream iOS XCFramework archive: "
                f"{archive}"
            )
        print(
            f"Missing upstream iOS xcframework archive: {archive}; "
            "using source-built LiteRtLm dylibs",
            flush=True,
        )
        specs = discover_source_built_ios_slices()
        return [
            stage_source_built_slice(spec, clean=clean, upstream_tag=upstream_tag)
            for spec in specs
        ]

    with tempfile.TemporaryDirectory(prefix="litert-lm-native-ios-") as temp:
        validate_official_archive_checksum(archive, upstream_tag)
        temp_dir = Path(temp)
        with zipfile.ZipFile(archive) as zip_file:
            zip_file.extractall(temp_dir)
        specs = discover_ios_slices(temp_dir)
        if clean:
            for arch in IOS_ARCH_ORDER:
                target_dir = BIN_DIR / "ios" / arch
                if target_dir.exists():
                    clean_staged_frameworks(target_dir)
        return [
            stage_slice(spec, clean=clean, upstream_tag=upstream_tag)
            for spec in specs
        ]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Package official upstream CLiteRTLM.xcframework slices as "
            "framework-style iOS runtime payloads."
        )
    )
    parser.add_argument("--upstream-tag", required=True)
    parser.add_argument(
        "--archive",
        type=Path,
        help=(
            "Path to CLiteRTLM.xcframework.zip. Defaults to "
            "dist/official/<tag>/CLiteRTLM.xcframework.zip."
        ),
    )
    parser.add_argument("--clean", action="store_true")
    parser.add_argument(
        "--require-official",
        action="store_true",
        help=(
            "Fail instead of using source-built dylibs when the official "
            "iOS XCFramework is unavailable."
        ),
    )
    args = parser.parse_args()

    archive = args.archive or (
        DIST_OFFICIAL_DIR / args.upstream_tag / "CLiteRTLM.xcframework.zip"
    )
    staged = package_ios_runtime(
        archive.resolve(),
        clean=args.clean,
        upstream_tag=args.upstream_tag,
        require_official=args.require_official,
    )
    print(f"Packaged {len(staged)} iOS LiteRT-LM runtime slices")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
