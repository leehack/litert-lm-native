"""Public ABI and bundled symbol isolation for the owner runtime."""
from __future__ import annotations

import re
from collections.abc import Set
from pathlib import Path

from litert_lm_symbols import (
    android_static_gpu_sampler_symbols,
    is_at_least,
    required_bridge_symbols,
    required_c_api_symbols,
    uses_c_api_v1,
)
from runtime_dependency_utils import elf_defined_symtab_functions, elf_exported_symbols, is_elf

TOOLS = Path(__file__).resolve().parent
BRIDGE = TOOLS.parent / "native" / "bridge"
C_API_1_2_EXPORTS = TOOLS / "fixtures" / "litert_lm_c_api_1_2_exports.txt"
APPLE_COREAI_EXPORT = "litert_lm_embedding_engine_settings_set_apple_coreai_compute_unit"
ELF_CARRY_EXPORTS = {
    "litert_lm_native_conversation_usage",
    "litert_lm_native_stream_chunk_get_finish_reason",
    "litert_lm_native_stream_chunk_usage",
}
ELF_PLATFORMS = {"android", "linux"}
ALLOWED_ELF_EXPORT_PREFIXES = ("litert_lm_", "stream_proxy_")


def validate_compatibility_tag(upstream_tag: str) -> None:
    if re.fullmatch(r"v\d+\.\d+\.\d+", upstream_tag) is None:
        raise ValueError("ELF symbol validation requires an upstream compatibility tag")


def uses_public_abi_contract(upstream_tag: str) -> bool:
    return is_at_least(upstream_tag, (0, 21, 0))


def _annotated_functions(paths: list[Path], export_macro: str) -> set[str]:
    declaration = re.compile(
        rf"\b(?:{export_macro})\b[^;{{}}#]*?\b([A-Za-z_]\w*)\s*\(",
    )
    names = set()
    for path in paths:
        source = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(encoding="utf-8"), flags=re.S)
        source = re.sub(r"(?m)^\s*#.*$", "", source)
        source = re.sub(r'\bLITERT_LM_C_API_DEPRECATED\(\s*"[^"]*"\s*\)', "", source)
        names.update(declaration.findall(source))
    return names


def _upstream_public_exports() -> set[str]:
    return set(C_API_1_2_EXPORTS.read_text(encoding="utf-8").splitlines())


def validate_source_c_api_exports(upstream_headers: Path) -> None:
    declared = _annotated_functions(sorted(upstream_headers.glob("*.h")), "LITERT_LM_C_API_EXPORT")
    expected = _upstream_public_exports()
    if declared != expected:
        raise RuntimeError(
            "The LiteRT-LM C API export inventory differs from the source headers. "
            f"New declarations: {', '.join(sorted(declared - expected)) or '(none)'}. "
            f"Missing declarations: {', '.join(sorted(expected - declared)) or '(none)'}. "
            f"Review and update {C_API_1_2_EXPORTS.name}."
        )


def required_public_exports(platform: str) -> set[str]:
    upstream = _upstream_public_exports()
    if platform not in {"ios", "macos"}:
        upstream.remove(APPLE_COREAI_EXPORT)
    # Some stream proxy entry points have no declaration outside the C implementation.
    owner = _annotated_functions(
        [*sorted(BRIDGE.glob("*.h")), BRIDGE / "litert_lm_bridge.c"],
        r"LITERT_LM_\w*EXPORT\w*",
    )
    return upstream | owner


def expected_elf_exports() -> set[str]:
    # These prefixed carry helpers have shipped in the ELF ABI since v0.21.0.
    return required_public_exports("linux") | ELF_CARRY_EXPORTS


def validate_required_public_exports(
    library: Path, exported: Set[str], required: set[str],
) -> None:
    missing = sorted(required - exported)
    if missing:
        raise RuntimeError(
            f"{library} is missing required public LiteRT-LM/bridge exports: " + ", ".join(missing)
        )


def _unexpected_export_samples(unexpected: set[str]) -> str:
    families = {
        "BoringSSL": lambda name: name.startswith(("EVP_", "CRYPTO_", "OPENSSL_", "BIO_")),
        "KleidiAI": lambda name: name.startswith("kai_"),
        "protobuf": lambda name: "protobuf" in name,
        "zlib": lambda name: name.startswith(("crc32", "adler32", "inflate", "deflate", "zlib")),
        "Oniguruma": lambda name: name.startswith(("onig_", "onigenc_", "Onig")),
        "XNNPACK": lambda name: name.startswith("xnn_"),
        "linker markers": lambda name: name.startswith(("__start_", "__stop_")),
    }
    remaining = sorted(unexpected)
    samples = []
    for family, matches in families.items():
        names = [name for name in remaining if matches(name)]
        if names:
            samples.append(f"{family}: {', '.join(names[:3])}")
            remaining = [name for name in remaining if not matches(name)]
    if remaining:
        samples.append(", ".join(remaining[:8]))
    return "; ".join(samples)


def validate_elf_symbol_visibility(library: Path, platform: str, upstream_tag: str) -> None:
    if platform not in ELF_PLATFORMS:
        return
    validate_compatibility_tag(upstream_tag)
    strict = uses_public_abi_contract(upstream_tag)
    if not strict and (platform != "android" or not uses_c_api_v1(upstream_tag)):
        return
    if not is_elf(library):
        raise RuntimeError(f"{library} is not a {platform} ELF runtime")

    # A defined nonlocal dynamic symbol with STV_HIDDEN still fails the link policy.
    dynamic = elf_exported_symbols(library, include_hidden=True)
    if strict:
        required = expected_elf_exports()
        unexpected = {
            name for name in dynamic
            if name not in required or not name.startswith(ALLOWED_ELF_EXPORT_PREFIXES)
        }
        if unexpected:
            raise RuntimeError(
                f"{library} has unexpected dynamic exports ({len(unexpected)}): "
                + _unexpected_export_samples(unexpected)
            )
    else:
        protobuf = sorted(name for name in dynamic if "protobuf" in name)
        if protobuf:
            raise RuntimeError(
                f"{library} exposes bundled protobuf dynamic symbols ({len(protobuf)}): "
                + ", ".join(protobuf[:8])
            )
        required = {
            name.decode("ascii")
            for name in required_c_api_symbols(upstream_tag) + required_bridge_symbols(upstream_tag)
        }
    validate_required_public_exports(library, elf_exported_symbols(library), required)


def validate_android_static_gpu_samplers(library: Path, upstream_tag: str) -> None:
    required = set(android_static_gpu_sampler_symbols(upstream_tag))
    if not required:
        return
    if uses_public_abi_contract(upstream_tag):
        functions = elf_defined_symtab_functions(library)
        if functions is None:
            raise RuntimeError(f"{library} has no .symtab to verify the GPU sampler functions (#120)")
    else:
        functions = elf_exported_symbols(library)
    missing = sorted(required - functions)
    if missing:
        raise RuntimeError(
            f"{library} does not define the GPU sampler functions "
            f"{', '.join(missing)}; generation fails on the GPU backend they serve (#120)"
        )
