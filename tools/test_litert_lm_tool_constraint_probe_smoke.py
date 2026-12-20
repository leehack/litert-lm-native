from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock

import litert_lm_tool_constraint_probe_smoke as smoke


class ToolConstraintProbeSmokeTest(unittest.TestCase):
    def test_requires_both_exports_and_exact_abi(self) -> None:
        for version, has_probe in ((0, True), (2, True), (1, False)):
            library = SimpleNamespace(
                litert_lm_native_tool_constraint_probe_abi_version=Mock(return_value=version)
            )
            if has_probe:
                library.litert_lm_native_probe_tool_call_constraint = Mock()
            with self.subTest(version=version, has_probe=has_probe), self.assertRaises(RuntimeError):
                smoke.bind_probe(library)

    def test_positive_and_negative_paths_require_exact_status_and_last_error(self) -> None:
        for expected, actual, error in (
            (0, 0, None),
            (12, 12, b"UNIMPLEMENTED: tool constraints"),
            (3, 3, b"INVALID_ARGUMENT: tools[1]"),
        ):
            probe = Mock(return_value=actual)
            last_error = Mock(return_value=error)
            with self.subTest(expected=expected), redirect_stdout(io.StringIO()):
                smoke.check_case(probe, last_error, 2, "auto", b"[]", b'"auto"', expected)
            probe.assert_called_once_with(2, b"[]", b'"auto"')
            self.assertEqual(last_error.call_count, int(expected != 0))

        for actual, error in ((0, None), (9, b"FAILED_PRECONDITION"), (12, None)):
            with self.subTest(actual=actual, error=error), redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, "auto"):
                    smoke.check_case(
                        Mock(return_value=actual), Mock(return_value=error),
                        2, "auto", b"[]", b'"auto"', 12,
                    )


if __name__ == "__main__":
    unittest.main()
