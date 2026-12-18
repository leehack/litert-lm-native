from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check_upstream_release
from check_upstream_release import evaluate_release, main
from validate_runtime_artifacts import OFFICIAL_APPLE_RUNTIME_ARCHIVES


COMMIT = "924e79c91542761242244e4f1651851f822e4cbb"
V0201_ORIGINAL_COMMIT = "12e5b6543934ee7a8707dbf8b8093dd232ce52d9"
V0201_MOVED_COMMIT = "e88157cd09316fbc8d55956c9e46a05c61c31f42"
V0202_COMMIT = "5a1cfa11ddc9c46c81a9641224ab4204c1ae8f83"
V0210_COMMIT = "a38b9962f8f24a65b23d2d870770e43d7da2c8f6"
V0201_BASELINE = {"tag": "v0.20.1", "commit": V0201_ORIGINAL_COMMIT}


def metadata(tag: str, commit: str, assets: tuple[str, ...]) -> dict:
    return {
        "tag": tag,
        "commit": commit,
        "assets": [{"name": name} for name in assets],
    }


class CheckUpstreamReleaseTest(unittest.TestCase):
    def test_malformed_candidate_fails_without_a_traceback_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            candidate = Path(temp) / "candidate.json"
            candidate.write_text("{", encoding="utf-8")
            with patch(
                "sys.argv",
                [
                    "check_upstream_release.py",
                    "--candidate",
                    str(candidate),
                    "--native-repository",
                    "leehack/litert-lm-native",
                ],
            ):
                with self.assertRaises(SystemExit):
                    main()

    def test_skips_same_commit_metadata_only_release(self) -> None:
        decision = evaluate_release(
            metadata("v0.16.1", "same-commit", ("litert_lm_main.macos_arm64",)),
            {"tag": "v0.16.0", "commit": "same-commit"},
        )

        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "same_upstream_commit")
        self.assertEqual(
            decision["missingAssets"], sorted(OFFICIAL_APPLE_RUNTIME_ARCHIVES)
        )

    def test_exact_published_stable_is_not_a_new_preparation(self) -> None:
        decision = evaluate_release(
            metadata("v0.17.0", COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.17.0", "commit": COMMIT, "releaseTag": "v0.17.0"},
            release_tag="v0.17.0",
        )

        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "same_upstream_commit")
        self.assertIsNone(decision["preparation"])

    def test_skips_new_commit_missing_required_official_assets(self) -> None:
        decision = evaluate_release(
            metadata("v0.17.0", "new-commit", ("CLiteRTLM.xcframework.zip",)),
            {"tag": "v0.16.0", "commit": "old-commit"},
        )

        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "missing_required_official_assets")
        self.assertEqual(
            decision["missingAssets"], ["CLiteRTLM_mac.xcframework.zip"]
        )

    def test_qualified_source_only_stable_tag_accepts_cli_assets(self) -> None:
        decision = evaluate_release(
            metadata("v0.20.2", V0202_COMMIT, ("litert_lm_macos_arm64.tar.gz",)),
            {"tag": "v0.20.1", "commit": V0201_MOVED_COMMIT},
        )
        self.assertTrue(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "ready")
        self.assertEqual(decision["missingAssets"], [])

    def test_other_stable_tags_still_require_official_assets(self) -> None:
        for candidate, baseline in (("v0.16.1", "v0.16.0"), ("v0.20.3", "v0.20.2")):
            with self.subTest(candidate=candidate):
                decision = evaluate_release(
                    metadata(candidate, "new-commit", ("litert_lm_macos_arm64.tar.gz",)),
                    {"tag": baseline, "commit": "old-commit"},
                )
                self.assertFalse(decision["shouldPrepare"])
                self.assertEqual(decision["reason"], "missing_required_official_assets")

    def test_allows_newer_runtime_release_with_required_assets(self) -> None:
        decision = evaluate_release(
            metadata("v0.17.0", "new-commit", OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.16.0", "commit": "old-commit"},
        )

        self.assertTrue(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "ready")
        self.assertEqual(decision["missingAssets"], [])
        self.assertEqual(decision["preparation"]["releaseTag"], "v0.17.0")
        self.assertEqual(
            decision["preparation"]["publicationApproval"], "prepare-only"
        )

    def test_rejects_older_or_moved_upstream_tags(self) -> None:
        rollback = evaluate_release(
            metadata("v0.15.9", "older-commit", OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.16.0", "commit": "baseline-commit"},
        )
        self.assertFalse(rollback["shouldPrepare"])
        self.assertEqual(rollback["reason"], "upstream_rollback")
        self.assertIsNone(rollback["preparation"])

        moved = evaluate_release(
            metadata("v0.16.0", "moved-commit", OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.16.0", "commit": "baseline-commit"},
        )
        self.assertFalse(moved["shouldPrepare"])
        self.assertEqual(moved["reason"], "upstream_tag_moved")
        self.assertIsNone(moved["preparation"])

        with self.assertRaisesRegex(ValueError, "must be exact stable"):
            evaluate_release(
                metadata(
                    "v0.16.0-1", "candidate-commit", OFFICIAL_APPLE_RUNTIME_ARCHIVES
                ),
                {"tag": "v0.16.0", "commit": "baseline-commit"},
            )

    def test_qualified_tag_move_allows_exact_rebuild(self) -> None:
        decision = evaluate_release(
            metadata("v0.20.1", V0201_MOVED_COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            V0201_BASELINE,
            allow_same_commit=True,
            release_tag="v0.20.1-3",
        )
        self.assertTrue(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "ready")
        self.assertEqual(decision["preparation"]["releaseTag"], "v0.20.1-3")

    def test_discovery_rejects_qualified_tag_move(self) -> None:
        decision = evaluate_release(
            metadata("v0.20.1", V0201_MOVED_COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            V0201_BASELINE,
        )
        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "upstream_tag_moved")
        self.assertIsNone(decision["preparation"])

    def test_explicit_rebuild_rejects_unqualified_tag_move(self) -> None:
        for tag, old_commit, new_commit in (
            ("v0.20.1", V0201_ORIGINAL_COMMIT, "a" * 40),
            ("v0.20.1", "a" * 40, V0201_MOVED_COMMIT),
            ("v0.20.1", V0201_MOVED_COMMIT, V0201_ORIGINAL_COMMIT),
            ("v0.20.2", V0201_ORIGINAL_COMMIT, V0201_MOVED_COMMIT),
        ):
            with self.subTest(tag=tag, old_commit=old_commit, new_commit=new_commit):
                decision = evaluate_release(
                    metadata(tag, new_commit, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
                    {"tag": tag, "commit": old_commit},
                    allow_same_commit=True,
                    release_tag=f"{tag}-3",
                )
                self.assertFalse(decision["shouldPrepare"])
                self.assertEqual(decision["reason"], "upstream_tag_moved")
                self.assertIsNone(decision["preparation"])

    def test_qualified_tag_move_still_requires_rebuild_tag_and_assets(self) -> None:
        candidate = metadata("v0.20.1", V0201_MOVED_COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES)
        decision = evaluate_release(candidate, V0201_BASELINE, allow_same_commit=True)
        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "exact_rebuild_tag_required")
        self.assertIsNone(decision["preparation"])

        for release_tag in ("v0.20.1", "v0.20.2-3"):
            with self.subTest(release_tag=release_tag), self.assertRaises(ValueError):
                evaluate_release(
                    candidate, V0201_BASELINE, allow_same_commit=True, release_tag=release_tag,
                )

        decision = evaluate_release(
            metadata("v0.20.1", V0201_MOVED_COMMIT, ("CLiteRTLM.xcframework.zip",)),
            V0201_BASELINE,
            allow_same_commit=True,
            release_tag="v0.20.1-3",
        )
        self.assertFalse(decision["shouldPrepare"])
        self.assertEqual(decision["reason"], "missing_required_official_assets")
        self.assertIsNone(decision["preparation"])

    def test_qualified_tag_move_matches_the_historical_pin(self) -> None:
        self.assertEqual(
            check_upstream_release.QUALIFIED_UPSTREAM_TAG_MOVES[("v0.20.1", V0201_ORIGINAL_COMMIT)],
            V0201_MOVED_COMMIT,
        )

    def test_workflow_pins_the_qualified_source(self) -> None:
        workflow = (
            Path(__file__).resolve().parents[1] / ".github/workflows/pr_release_qualification.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("  QUALIFICATION_UPSTREAM_TAG: v0.21.0", workflow.splitlines())
        self.assertIn(f"  QUALIFICATION_UPSTREAM_COMMIT: {V0210_COMMIT}", workflow.splitlines())

    def test_explicit_rebuild_may_reuse_commit_but_still_requires_assets(self) -> None:
        decision = evaluate_release(
            metadata("v0.16.0", COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.16.0", "commit": COMMIT},
            allow_same_commit=True,
            release_tag="v0.16.0-3",
        )
        self.assertTrue(decision["shouldPrepare"])
        self.assertEqual(decision["preparation"]["releaseTag"], "v0.16.0-3")
        self.assertNotEqual(
            decision["preparation"]["releaseTag"], decision["candidate"]["tag"]
        )

        blocked = evaluate_release(
            metadata("v0.16.0", COMMIT, ("CLiteRTLM.xcframework.zip",)),
            {"tag": "v0.16.0", "commit": COMMIT},
            allow_same_commit=True,
            release_tag="v0.16.0-3",
        )
        self.assertFalse(blocked["shouldPrepare"])
        self.assertEqual(blocked["reason"], "missing_required_official_assets")

        missing_tag = evaluate_release(
            metadata("v0.16.0", COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
            {"tag": "v0.16.0", "commit": COMMIT},
            allow_same_commit=True,
        )
        self.assertFalse(missing_tag["shouldPrepare"])
        self.assertEqual(missing_tag["reason"], "exact_rebuild_tag_required")
        self.assertIsNone(missing_tag["preparation"])

        with self.assertRaisesRegex(ValueError, "native rebuild tag"):
            evaluate_release(
                metadata("v0.16.0", COMMIT, OFFICIAL_APPLE_RUNTIME_ARCHIVES),
                {"tag": "v0.16.0", "commit": COMMIT},
                allow_same_commit=True,
                release_tag="v0.16.0",
            )


if __name__ == "__main__":
    unittest.main()
