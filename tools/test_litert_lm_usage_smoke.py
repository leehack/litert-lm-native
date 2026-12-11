from __future__ import annotations

import ctypes
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

import litert_lm_usage_smoke as smoke

PROMPT_TOKENS = {smoke.COUNT_PROMPT: 20, smoke.STORY_PROMPT: 18}
NATURAL_TOKENS = 12


def usage(prompt: int, completion: int) -> smoke.Usage:
    return smoke.Usage(1, smoke.FLAG_AVAILABLE, prompt, completion, -1)


UNAVAILABLE = smoke.Usage(0, 0, -1, -1, -1)


class FakeConversation:
    """Greedy model: emits NATURAL_TOKENS tokens, then end of generation."""

    count_completion = staticmethod(lambda cap: min(cap, NATURAL_TOKENS))

    def __init__(self, _api, _engine) -> None:
        self.last = UNAVAILABLE

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        pass

    def first_turn_prompt_tokens(self, prompt: str) -> int:
        return PROMPT_TOKENS[prompt]

    def stream(self, prompt, cap, *, cancel_after_first_chunk=False):
        if cancel_after_first_chunk:
            self.last = usage(PROMPT_TOKENS[prompt], 2)
            return smoke.Turn("cancelled", self.last, self.last, "a", ("CANCELLED",))
        completion = self.count_completion(cap)
        reason = "stop" if cap > NATURAL_TOKENS else "length"
        self.last = usage(PROMPT_TOKENS[prompt], completion)
        return smoke.Turn(reason, self.last, self.last, "1," * completion, ())

    def send(self, message, _cap):
        if message.startswith(b"{not"):
            self.last = UNAVAILABLE
            return 1, self.last
        self.last = usage(PROMPT_TOKENS[smoke.COUNT_PROMPT], NATURAL_TOKENS)
        return 0, self.last


class UsageSmokeTest(unittest.TestCase):
    def test_struct_matches_the_32_byte_wire_layout(self) -> None:
        self.assertEqual(ctypes.sizeof(smoke.NativeUsage), 32)
        self.assertEqual(
            [getattr(smoke.NativeUsage, name).offset for name, _ in smoke.NativeUsage._fields_],
            [0, 4, 8, 16, 24])

    def test_abi_only_expects_usage_only_for_patched_tags(self) -> None:
        self.assertEqual(smoke.expected_usage_abi_version("v0.20.1"), 1)
        self.assertEqual(smoke.expected_usage_abi_version("v0.20.2"), 1)
        self.assertEqual(smoke.expected_usage_abi_version("v0.20.0"), 0)
        with self.assertRaisesRegex(RuntimeError, "no explicit decision"):
            smoke.expected_usage_abi_version("v0.20.3")

    def test_abi_only_main_requires_version_and_struct_size(self) -> None:
        argv = ["smoke", "--library", "runtime.so", "--abi-only", "--upstream-tag", "v0.20.2"]
        for version, size, expected in ((1, 32, 0), (0, 32, 1), (2, 32, 1), (1, 24, 1)):
            library = SimpleNamespace(
                litert_lm_native_usage_abi_version=Mock(return_value=version),
                litert_lm_native_usage_struct_size=Mock(return_value=size))
            with self.subTest(version=version, size=size), patch.object(sys, "argv", argv), \
                    patch.object(smoke, "bind", return_value=SimpleNamespace(library=library)), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(smoke.main(), expected)

    def test_unavailable_requires_the_fail_closed_sentinel(self) -> None:
        self.assertTrue(UNAVAILABLE.unavailable)
        self.assertFalse(smoke.Usage(0, 0, 0, 0, -1).unavailable)
        self.assertTrue(usage(1, 0).available)
        self.assertFalse(smoke.Usage(1, smoke.FLAG_AVAILABLE, 1, 0, 0).available)

    def test_qualification_accepts_exact_counts(self) -> None:
        with patch.object(smoke, "Conversation", FakeConversation):
            _, failures = smoke.qualify(None, None)
        self.assertEqual(failures, [])

    def test_qualification_rejects_counts_that_include_end_of_generation(self) -> None:
        class CountsStopToken(FakeConversation):
            count_completion = staticmethod(lambda cap: min(cap, NATURAL_TOKENS + 1))

        with patch.object(smoke, "Conversation", CountsStopToken):
            _, failures = smoke.qualify(None, None)
        # The cap below the reported count still ends naturally.
        self.assertIn("cutoff at cap: finish stop", failures)

    def test_qualification_rejects_stale_usage_after_a_failed_send(self) -> None:
        class KeepsStaleUsage(FakeConversation):
            def send(self, message, cap):
                if message.startswith(b"{not"):
                    return 1, self.last
                return super().send(message, cap)

        with patch.object(smoke, "Conversation", KeepsStaleUsage):
            _, failures = smoke.qualify(None, None)
        self.assertEqual([f.split(":")[0] for f in failures], ["invalid message"])

    def test_qualification_rejects_a_prompt_count_off_the_rendered_turn(self) -> None:
        class CountsHistory(FakeConversation):
            def first_turn_prompt_tokens(self, prompt):
                return PROMPT_TOKENS[prompt] - 1

        with patch.object(smoke, "Conversation", CountsHistory), \
                redirect_stderr(io.StringIO()):
            _, failures = smoke.qualify(None, None)
        self.assertTrue(failures[0].startswith("natural: prompt"), failures)


if __name__ == "__main__":
    unittest.main()
