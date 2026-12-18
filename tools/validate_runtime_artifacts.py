#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from litert_lm_symbols import (
    has_prebuilt_apple_litert_companions,
    has_prebuilt_apple_metal_accelerator,
    has_prebuilt_topk_samplers,
    is_at_least,
)
from windows_dxc import dxc_license_paths, dxc_runtime_paths, requires_dxc

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_RUNTIME_ARTIFACTS = [
    Path("bin/android/arm64/libLiteRtLm.so"),
    Path("bin/android/x64/libLiteRtLm.so"),
    Path("bin/ios/arm64/LiteRtLm.framework/LiteRtLm"),
    Path("bin/ios/arm64/CLiteRTLM.framework/CLiteRTLM"),
    Path("bin/ios/arm64-sim/LiteRtLm.framework/LiteRtLm"),
    Path("bin/ios/arm64-sim/CLiteRTLM.framework/CLiteRTLM"),
    Path("bin/linux/arm64/libLiteRtLm.so"),
    Path("bin/linux/x64/libLiteRtLm.so"),
    Path("bin/macos/arm64/libCLiteRTLM_mac.dylib"),
    Path("bin/macos/arm64/libLiteRtLm.dylib"),
    Path("bin/windows/x64/LiteRtLm.dll"),
]

V0_16_IOS_GPU_ARTIFACTS = [
    Path("bin/ios/arm64/LiteRtMetalAccelerator.framework/LiteRtMetalAccelerator"),
    Path("bin/ios/arm64-sim/LiteRtMetalAccelerator.framework/LiteRtMetalAccelerator"),
]

APPLE_METAL_ACCELERATOR_ARTIFACTS = V0_16_IOS_GPU_ARTIFACTS + [
    Path("bin/ios/arm64/libLiteRtMetalAccelerator.dylib"),
    Path("bin/ios/arm64-sim/libLiteRtMetalAccelerator.dylib"),
    Path("bin/macos/arm64/libLiteRtMetalAccelerator.dylib"),
]

APPLE_LITERT_COMPANION_ARTIFACTS = [
    Path("bin/ios/arm64/libLiteRt.dylib"),
    Path("bin/ios/arm64-sim/libLiteRt.dylib"),
    Path("bin/macos/arm64/libLiteRt.dylib"),
    Path("bin/macos/arm64/libLiteRtWebGpuAccelerator.dylib"),
]

PREBUILT_SAMPLER_IOS_ARTIFACTS = [
    Path("bin/ios/arm64/LiteRtTopKMetalSampler.framework/LiteRtTopKMetalSampler"),
    Path("bin/ios/arm64-sim/LiteRtTopKMetalSampler.framework/LiteRtTopKMetalSampler"),
]

OFFICIAL_APPLE_RUNTIME_ARCHIVES = (
    "CLiteRTLM.xcframework.zip",
    "CLiteRTLM_mac.xcframework.zip",
)

EXPECTED_OFFICIAL_RELEASE_ASSETS = {
    "v0.21.0": (
        *OFFICIAL_APPLE_RUNTIME_ARCHIVES,
        "litert_lm_c_api-1.2.0.zip",
        "litert_lm_main.android_x86_64",
        "litert_lm_main.linux_x86_64",
    ),
}

SOURCE_ONLY_STABLE_TAGS = frozenset({"v0.20.2"})


def stable_requires_official_assets(upstream_tag: str | None) -> bool:
    return bool(upstream_tag) and upstream_tag not in SOURCE_ONLY_STABLE_TAGS


def required_runtime_artifacts(
    upstream_tag: str, *, include_official_assets: bool = True
) -> list[Path]:
    required = list(REQUIRED_RUNTIME_ARTIFACTS)
    if is_at_least(upstream_tag, (0, 16, 0)):
        if has_prebuilt_apple_metal_accelerator(upstream_tag):
            required.extend(V0_16_IOS_GPU_ARTIFACTS)
        if has_prebuilt_topk_samplers(upstream_tag):
            required.extend(PREBUILT_SAMPLER_IOS_ARTIFACTS)
    if requires_dxc(upstream_tag):
        required.extend(dxc_runtime_paths())
    if include_official_assets:
        required.extend(
            Path("dist") / "official" / upstream_tag / archive
            for archive in EXPECTED_OFFICIAL_RELEASE_ASSETS.get(
                upstream_tag, OFFICIAL_APPLE_RUNTIME_ARCHIVES
            )
        )
    return required


def forbidden_runtime_artifacts(upstream_tag: str) -> list[Path]:
    forbidden: list[Path] = []
    if not has_prebuilt_apple_metal_accelerator(upstream_tag):
        forbidden.extend(APPLE_METAL_ACCELERATOR_ARTIFACTS)
    if not has_prebuilt_apple_litert_companions(upstream_tag):
        forbidden.extend(APPLE_LITERT_COMPANION_ARTIFACTS)
    return forbidden


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate that release packaging contains upstream runtime libraries."
    )
    parser.add_argument("--upstream-tag", required=True)
    parser.add_argument(
        "--allow-missing-official-assets",
        action="store_true",
        help=(
            "Validate source-built runtimes without requiring the upstream "
            "official Apple release archives."
        ),
    )
    args = parser.parse_args()

    include_official_assets = not args.allow_missing_official_assets
    required = required_runtime_artifacts(
        args.upstream_tag, include_official_assets=include_official_assets
    )
    required_with_licences = required + (
        dxc_license_paths() if requires_dxc(args.upstream_tag) else []
    )
    missing = [
        path for path in required_with_licences if not (REPO_ROOT / path).is_file()
    ]
    if missing:
        formatted = "\n".join(f"- {path.as_posix()}" for path in missing)
        raise SystemExit(f"Missing required runtime artifacts:\n{formatted}")
    unused = [
        path
        for path in forbidden_runtime_artifacts(args.upstream_tag)
        if (REPO_ROOT / path).exists()
    ]
    if unused:
        formatted = "\n".join(f"- {path.as_posix()}" for path in unused)
        raise SystemExit(f"Runtime packaging contains unused artifacts:\n{formatted}")

    print(f"Validated {len(required_with_licences)} required runtime artifacts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
