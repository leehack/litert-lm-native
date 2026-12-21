#!/usr/bin/env python3
"""Check the packaged tool-constraint probe using a real CPU engine."""
from __future__ import annotations

import argparse
import ctypes
import sys
import tempfile
from pathlib import Path

from litert_lm_c_api import CApi

OK = 0
INVALID_ARGUMENT = 3
UNIMPLEMENTED = 12
VALID_TOOL = (
    b'{"type":"function","function":{"name":"set_mode","parameters":'
    b'{"type":"object","properties":{"mode":{"type":"string","enum":["alpha"]}},'
    b'"required":["mode"]}}}'
)
TOOLS = b"[" + VALID_TOOL + b"]"


def bind_probe(library):
    try:
        version = library.litert_lm_native_tool_constraint_probe_abi_version
        probe = library.litert_lm_native_probe_tool_call_constraint
    except AttributeError as error:
        raise RuntimeError(f"runtime lacks tool constraint probe export: {error}") from error
    version.restype = ctypes.c_int32
    version.argtypes = []
    probe.restype = ctypes.c_int
    probe.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    abi = version()
    if abi != 1:
        raise RuntimeError(f"tool constraint probe ABI = {abi}, expected 1")
    print("tool constraint probe ABI = 1", flush=True)
    return probe


def check_case(probe, last_error, engine: int, label: str,
               tools: bytes, choice: bytes | None, expected: int) -> None:
    status = probe(engine, tools, choice)
    detail = last_error() if status else None
    message = detail.decode("utf-8", errors="replace") if detail else ""
    print(f"{label}: status {status}, expected {expected}"
          + (f" ({message})" if message else ""), flush=True)
    if status != expected:
        raise RuntimeError(f"{label}: expected {expected}, got {status}")
    if status and not message:
        raise RuntimeError(f"{label}: missing last error for status {status}")


def run_cases(api: CApi, probe, engine: int, expect_supported: bool) -> None:
    expected = OK if expect_supported else UNIMPLEMENTED
    cases = [
        ("default", TOOLS, None, expected),
        ("auto", TOOLS, b'"auto"', expected),
        ("required", TOOLS, b'"required"', expected),
        ("malformed JSON", b"[", None, INVALID_ARGUMENT),
        ("empty tools", b"[]", None, INVALID_ARGUMENT),
        ("bad choice", TOOLS, b'"unknown"', INVALID_ARGUMENT),
        ("none", TOOLS, b'"none"', INVALID_ARGUMENT),
        ("empty object", b"[{}]", b'"auto"', INVALID_ARGUMENT),
        ("mixed valid and empty object", b"[" + VALID_TOOL + b",{}]",
         b'"auto"', INVALID_ARGUMENT),
        ("non-string name", b'[{"name":42}]', b'"auto"', INVALID_ARGUMENT),
        ("duplicate names", b"[" + VALID_TOOL + b',{"name":"set_mode"}]',
         b'"auto"', INVALID_ARGUMENT),
    ]
    if expect_supported:
        cases.extend([
            ("bad tool name", b'[{"name":"bad tool name"}]', b'"auto"', INVALID_ARGUMENT),
            ("forced missing tool", TOOLS,
             b'{"type":"function","function":{"name":"missing"}}', INVALID_ARGUMENT),
            ("allowed missing tool", TOOLS,
             b'{"type":"allowed_tools","allowed_tools":{"mode":"required",'
             b'"tools":[{"type":"function","function":{"name":"missing"}}]}}',
             INVALID_ARGUMENT),
        ])
    clear_error = api.library.litert_lm_clear_last_error
    clear_error.argtypes = []
    clear_error.restype = None
    for label, tools, choice, status in cases:
        clear_error()
        check_case(probe, api.library.litert_lm_get_last_error_message,
                   engine, label, tools, choice, status)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--expect-supported", action="store_true")
    args = parser.parse_args()

    try:
        api = CApi(args.library.resolve())
        probe = bind_probe(api.library)
        api.set_min_log_level(3)
        with tempfile.TemporaryDirectory(prefix="litert-lm-tool-constraint-",
                                         ignore_cleanup_errors=True) as cache:
            settings = api.engine_settings_create(str(args.model.resolve()), "cpu")
            try:
                api.engine_settings_set_num_threads(settings, 2)
                api.engine_settings_set_cache_dir(settings, cache)
                engine = api.engine_create(settings)
                try:
                    run_cases(api, probe, engine, args.expect_supported)
                finally:
                    api.library.litert_lm_engine_delete(engine)
            finally:
                api.library.litert_lm_engine_settings_delete(settings)
    except (AttributeError, OSError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
