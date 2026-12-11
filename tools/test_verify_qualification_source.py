from __future__ import annotations

import unittest
from unittest.mock import patch

from verify_qualification_source import main, verify_source


OLD_COMMIT = "945edf38faa78b4ead9d09ec5b07f266ee2029c1"
COMMIT = "e9fd8c53ff968071774206163027dd84bedfe925"


class VerifyQualificationSourceTest(unittest.TestCase):
    def test_cli_accepts_exact_tag_commit(self) -> None:
        with patch("sys.argv", ["verify_qualification_source.py", "--tag", "v0.17.0", "--commit", COMMIT]), patch(
            "verify_qualification_source.resolve_upstream_commit", return_value=COMMIT
        ) as resolve:
            self.assertEqual(main(), 0)
        resolve.assert_called_once_with("v0.17.0")

    def test_cli_rejects_tag_drift(self) -> None:
        with patch("sys.argv", ["verify_qualification_source.py", "--tag", "v0.17.0", "--commit", OLD_COMMIT]), patch(
            "verify_qualification_source.resolve_upstream_commit", return_value=COMMIT
        ) as resolve:
            with self.assertRaisesRegex(ValueError, "moved.*rerun all builds"):
                main()
        resolve.assert_called_once_with("v0.17.0")

    def test_retag_rejects_previously_qualified_commit(self) -> None:
        with patch("verify_qualification_source.resolve_upstream_commit", return_value=COMMIT):
            with self.assertRaisesRegex(ValueError, "moved.*rerun all builds"):
                verify_source("v0.17.0", OLD_COMMIT)

    def test_v0201_retag_accepts_only_the_new_pin(self) -> None:
        original = "12e5b6543934ee7a8707dbf8b8093dd232ce52d9"
        moved = "e88157cd09316fbc8d55956c9e46a05c61c31f42"
        with patch("verify_qualification_source.resolve_upstream_commit", return_value=moved):
            with self.assertRaisesRegex(ValueError, f"expected {original}, got {moved}"):
                verify_source("v0.20.1", original)
            verify_source("v0.20.1", moved)

    def test_v0202_retag_rejects_current_pin(self) -> None:
        qualified = "5a1cfa11ddc9c46c81a9641224ab4204c1ae8f83"
        with patch("verify_qualification_source.resolve_upstream_commit", return_value="a" * 40):
            with self.assertRaisesRegex(ValueError, f"v0.20.2 moved: expected {qualified}"):
                verify_source("v0.20.2", qualified)

    def test_malformed_pin_fails_before_network(self) -> None:
        with patch("verify_qualification_source.resolve_upstream_commit") as resolve:
            with self.assertRaisesRegex(ValueError, "40-hex"):
                verify_source("v0.17.0", COMMIT[:12])
        resolve.assert_not_called()

    def test_resolution_failure_fails_closed(self) -> None:
        with patch("verify_qualification_source.resolve_upstream_commit", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                verify_source("v0.17.0", COMMIT)
