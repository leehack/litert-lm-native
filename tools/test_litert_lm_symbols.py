from __future__ import annotations

import re
import unittest
from pathlib import Path

from litert_lm_symbols import (
    BRIDGE_SYMBOLS,
    ENGINE_SLOT_SYMBOLS,
    V0_15_C_API_SYMBOLS,
    V0_16_ASR_BRIDGE_SYMBOLS,
    V1_2_C_API_SYMBOLS,
    has_asr_bridge,
    in_process_litert_abi_version,
    required_bridge_symbols,
    required_c_api_symbols,
    uses_stream_chunk_api,
)


class LiteRtLmSymbolsTest(unittest.TestCase):
    def test_v0171_keeps_stream_and_asr_abi_requirements(self) -> None:
        self.assertEqual(required_c_api_symbols("v0.17.1"), required_c_api_symbols("v0.17.0"))
        self.assertEqual(required_bridge_symbols("v0.17.1"), required_bridge_symbols("v0.17.0"))
        self.assertTrue(has_asr_bridge("v0.17.1"))
        self.assertTrue(uses_stream_chunk_api("v0.17.1"))

    def test_stream_chunk_symbols_start_at_v015(self) -> None:
        v014_symbols = required_c_api_symbols("v0.14.0-native.2")
        v015_symbols = required_c_api_symbols("v0.15.0")

        self.assertTrue(set(V0_15_C_API_SYMBOLS).isdisjoint(v014_symbols))
        self.assertTrue(set(V0_15_C_API_SYMBOLS).issubset(v015_symbols))
        self.assertFalse(uses_stream_chunk_api("v0.14.0-native.2"))
        self.assertTrue(uses_stream_chunk_api("v0.15.0"))

    def test_c_api_1_2_symbols_start_at_v0210(self) -> None:
        v0202_symbols = required_c_api_symbols("v0.20.2")
        v0210_symbols = required_c_api_symbols("v0.21.0")

        self.assertTrue(set(V1_2_C_API_SYMBOLS).isdisjoint(v0202_symbols))
        self.assertTrue(set(V1_2_C_API_SYMBOLS).issubset(v0210_symbols))
        self.assertEqual(required_c_api_symbols("v0.21.0-1"), v0210_symbols)

    def test_tool_constraint_probe_exports_start_at_v0210(self) -> None:
        probe_exports = {
            b"litert_lm_native_tool_constraint_probe_abi_version",
            b"litert_lm_native_probe_tool_call_constraint",
        }
        self.assertTrue(probe_exports.isdisjoint(required_bridge_symbols("v0.20.2")))
        self.assertTrue(probe_exports.issubset(required_bridge_symbols("v0.21.0")))

    def test_asr_bridge_symbols_start_at_v016(self) -> None:
        v015_symbols = required_bridge_symbols("v0.15.0-native.3")
        v016_symbols = required_bridge_symbols("v0.16.0")

        self.assertTrue(set(V0_16_ASR_BRIDGE_SYMBOLS).isdisjoint(v015_symbols))
        self.assertTrue(set(V0_16_ASR_BRIDGE_SYMBOLS).issubset(v016_symbols))
        self.assertFalse(has_asr_bridge("v0.15.0-native.3"))
        self.assertTrue(has_asr_bridge("v0.16.0"))

    def test_asr_bridge_fails_closed_after_the_last_qualified_baseline(self) -> None:
        for tag in ("v0.16.0", "v0.19.1", "v0.20.0-2", "v0.20.1", "v0.20.1-1", "v0.20.2", "v0.20.2-1", "v0.21.0", "v0.21.0-1"):
            self.assertTrue(has_asr_bridge(tag), tag)
        for tag in ("v0.21.1", "v0.22.0", "v99.0.0"):
            with self.subTest(tag), self.assertRaisesRegex(RuntimeError, tag):
                has_asr_bridge(tag)
            with self.subTest(tag), self.assertRaises(RuntimeError):
                required_bridge_symbols(tag)

    def test_every_bridge_export_is_required(self) -> None:
        bridge = (Path(__file__).resolve().parents[1]
                  / "native/bridge/litert_lm_bridge.c").read_text(encoding="utf-8")
        exports = set(re.findall(
            r"^LITERT_LM_BRIDGE_EXPORT [^(]*?\b(\w+)\(", bridge, re.MULTILINE))
        self.assertIn("stream_proxy_finish_reason_abi_version", exports)
        self.assertIn("stream_proxy_get_finish_reason", exports)
        self.assertIn("litert_lm_native_text_lora_abi_version", exports)
        self.assertIn("litert_lm_native_supports_text_lora", exports)
        self.assertIn("stream_proxy_get_usage", exports)
        self.assertIn("litert_lm_native_conversation_get_last_usage", exports)
        self.assertEqual({symbol.decode() for symbol in BRIDGE_SYMBOLS}, exports)
        for tag in ("v0.15.0", "v0.17.1", "v0.18.0"):
            self.assertTrue(set(BRIDGE_SYMBOLS).issubset(required_bridge_symbols(tag)))

    def test_in_process_litert_marker_starts_at_v019(self) -> None:
        for tag in ("v0.15.0", "v0.18.1"):
            self.assertEqual(in_process_litert_abi_version(tag), 0)
        for tag in ("v0.19.0", "v0.19.1", "v0.20.0"):
            self.assertEqual(in_process_litert_abi_version(tag), 1)

    def test_npu_turn_progress_exports_are_required_for_current_builds(self) -> None:
        progress = {
            b"litert_lm_native_npu_turn_progress_abi_version",
            b"litert_lm_native_npu_turn_participating",
        }
        self.assertTrue(progress.issubset(required_bridge_symbols("v0.20.0")))
        self.assertTrue(progress.isdisjoint(required_bridge_symbols("v0.19.1")))

    def test_engine_slot_exports_are_required_for_c_api_v1_runtimes(self) -> None:
        slot = set(ENGINE_SLOT_SYMBOLS)
        self.assertEqual(len(slot), 6)
        for tag in ("v0.19.0", "v0.20.1", "v0.20.1-2"):
            self.assertTrue(slot.issubset(required_bridge_symbols(tag)), tag)
        for tag in ("v0.18.1", "v0.17.1"):
            self.assertTrue(slot.isdisjoint(required_bridge_symbols(tag)), tag)

    def test_engine_slot_exports_match_the_header_and_source(self) -> None:
        native = Path(__file__).resolve().parents[1] / "native/bridge"
        names = {symbol.decode() for symbol in ENGINE_SLOT_SYMBOLS}
        header = (native / "engine_slot.h").read_text(encoding="utf-8")
        source = (native / "engine_slot.cc").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(
            r"LITERT_LM_BRIDGE_EXPORT[^;(]*?\b(litert_lm_native_engine_slot_\w+)\(",
            header, re.DOTALL)), names)
        for name in names:
            self.assertRegex(source, rf"\b{name}\(")


if __name__ == "__main__":
    unittest.main()
