from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from publication_state import release_notes
from release_result import (
    build_result,
    load_json_object,
    main,
    validate_published_result,
)

from test_device_evidence import receipt

UPSTREAM = "924e79c91542761242244e4f1651851f822e4cbb"
NATIVE = "451ba0ce7c366972b4dc0e58f08ffe590958f943"


class ReleaseResultTest(unittest.TestCase):
    def manifest(self) -> dict:
        return {
            "schemaVersion": 2,
            "release": {"tag": "v0.16.0-3", "githubPrerelease": True},
            "upstream": {
                "tag": "v0.16.0",
                "commit": UPSTREAM,
                "compatibilityTag": "v0.16.0",
            },
            "native": {"commit": NATIVE},
            "platforms": [{"platform": "linux", "arch": "x64"}],
            "artifacts": [{"path": "bin/linux/x64/libLiteRtLm.so"}],
            "realModelSmokes": [{"platform": "linux", "arch": "x64", "result": "pass"}],
        }

    def test_result_binds_correlation_run_inputs_and_release_digests(self) -> None:
        result = build_result(
            manifest=self.manifest(),
            correlation_id="llamadart-42-1",
            repository="leehack/litert-lm-native",
            run_id=42,
            run_attempt=1,
            run_url="https://github.com/leehack/litert-lm-native/actions/runs/42",
            approval="publish",
            outcome="validated-for-publication",
            release_tag="v0.16.0-3",
            upstream_tag="v0.16.0",
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact="release-candidate-v0.16.0-3-llamadart-42-1",
            release_metadata={
                "id": 7,
                "html_url": "https://github.com/example/releases/tag/v0.16.0-3",
                "tag_name": "v0.16.0-3",
                "target_commitish": NATIVE,
                "name": "LiteRT-LM v0.16.0-3",
                "body": release_notes(
                    release_tag="v0.16.0-3",
                    upstream_tag="v0.16.0",
                    upstream_commit=UPSTREAM,
                    compatibility_tag="v0.16.0",
                    native_commit=NATIVE,
                    correlation_id="llamadart-42-1",
                    workflow_run_id=42,
                ),
                "draft": True,
                "prerelease": True,
                "assets": [
                    {"name": "manifest.json", "digest": "sha256:" + "a" * 64},
                    {"name": "release-result.json", "digest": "sha256:" + "b" * 64},
                ],
            },
        )
        self.assertEqual(result["correlationId"], "llamadart-42-1")
        self.assertEqual(result["workflow"]["runId"], 42)
        self.assertEqual(result["release"]["id"], 7)
        self.assertEqual(
            result["release"]["assetDigests"]["manifest.json"],
            "sha256:" + "a" * 64,
        )

    def test_invalid_correlation_and_missing_digest_are_rejected(self) -> None:
        common = dict(
            manifest=self.manifest(),
            repository="leehack/litert-lm-native",
            run_id=42,
            run_attempt=1,
            run_url="https://github.com/leehack/litert-lm-native/actions/runs/42",
            approval="publish",
            outcome="validated-for-publication",
            release_tag="v0.16.0-3",
            upstream_tag="v0.16.0",
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact="candidate",
        )
        with self.assertRaisesRegex(ValueError, "correlation"):
            build_result(correlation_id="bad value", **common)
        for section in ("release", "upstream", "native"):
            with self.subTest(section=section):
                malformed = self.manifest()
                malformed[section] = []
                with self.assertRaisesRegex(
                    ValueError, f"manifest {section} must be an object"
                ):
                    build_result(
                        correlation_id="valid",
                        **{**common, "manifest": malformed},
                    )
        with self.assertRaisesRegex(ValueError, "digests"):
            build_result(
                correlation_id="valid",
                release_metadata={
                    "id": 7,
                    "html_url": "https://example.invalid/release/7",
                    "tag_name": "v0.16.0-3",
                    "target_commitish": NATIVE,
                    "name": "LiteRT-LM v0.16.0-3",
                    "body": release_notes(
                        release_tag="v0.16.0-3",
                        upstream_tag="v0.16.0",
                        upstream_commit=UPSTREAM,
                        compatibility_tag="v0.16.0",
                        native_commit=NATIVE,
                        correlation_id="valid",
                        workflow_run_id=42,
                    ),
                    "draft": True,
                    "prerelease": True,
                    "assets": [{"name": "manifest.json", "digest": None}],
                },
                **common,
            )
        for assets, expected in (
            ([{"digest": "sha256:" + "a" * 64}], "non-empty names"),
            ([{"name": "manifest.json"}], "non-empty names"),
            (
                [
                    {"name": "manifest.json", "digest": "sha256:" + "a" * 64},
                    {"name": "manifest.json", "digest": "sha256:" + "a" * 64},
                ],
                "duplicate name",
            ),
        ):
            with self.subTest(expected=expected):
                metadata = {
                    "id": 7,
                    "html_url": "https://example.invalid/release/7",
                    "tag_name": "v0.16.0-3",
                    "target_commitish": NATIVE,
                    "name": "LiteRT-LM v0.16.0-3",
                    "body": release_notes(
                        release_tag="v0.16.0-3",
                        upstream_tag="v0.16.0",
                        upstream_commit=UPSTREAM,
                        compatibility_tag="v0.16.0",
                        native_commit=NATIVE,
                        correlation_id="valid",
                        workflow_run_id=42,
                    ),
                    "draft": True,
                    "prerelease": True,
                    "assets": assets,
                }
                with self.assertRaisesRegex(ValueError, expected):
                    build_result(
                        correlation_id="valid",
                        release_metadata=metadata,
                        **common,
                    )
        mismatched = {
            "id": 7,
            "html_url": "https://example.invalid/release/7",
            "tag_name": "wrong",
            "target_commitish": NATIVE,
            "name": "LiteRT-LM v0.16.0-3",
            "body": "wrong",
            "draft": False,
            "prerelease": True,
            "assets": [],
        }
        with self.assertRaisesRegex(ValueError, "exact transaction"):
            build_result(
                correlation_id="valid",
                release_metadata=mismatched,
                **common,
            )

    def test_exact_published_result_is_terminal_and_mismatch_rejects(self) -> None:
        metadata = {
            "id": 7,
            "html_url": "https://example.invalid/release/7",
            "tag_name": "v0.16.0-3",
            "target_commitish": NATIVE,
            "name": "LiteRT-LM v0.16.0-3",
            "body": release_notes(
                release_tag="v0.16.0-3",
                upstream_tag="v0.16.0",
                upstream_commit=UPSTREAM,
                compatibility_tag="v0.16.0",
                native_commit=NATIVE,
                correlation_id="valid",
                workflow_run_id=42,
            ),
            "draft": True,
            "prerelease": True,
            "assets": [
                {"name": "manifest.json", "digest": "sha256:" + "a" * 64},
                {"name": "release-result.json", "digest": "sha256:" + "b" * 64},
            ],
        }
        result = build_result(
            manifest=self.manifest(),
            correlation_id="valid",
            repository="leehack/litert-lm-native",
            run_id=42,
            run_attempt=1,
            run_url="https://github.com/leehack/litert-lm-native/actions/runs/42",
            approval="publish",
            outcome="validated-for-publication",
            release_tag="v0.16.0-3",
            upstream_tag="v0.16.0",
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact="candidate",
            release_metadata=metadata,
        )
        self.assertEqual(
            result["release"]["url"],
            "https://github.com/leehack/litert-lm-native/releases/tag/v0.16.0-3",
        )
        metadata["html_url"] = result["release"]["url"]
        metadata["draft"] = False
        validate_published_result(
            result,
            manifest=self.manifest(),
            correlation_id="valid",
            repository="leehack/litert-lm-native",
            release_tag="v0.16.0-3",
            upstream_tag="v0.16.0",
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact="candidate",
            release_metadata=metadata,
        )
        canonical_url = result["release"]["url"]
        for wrong_url in (
            "https://github.com/foreign/repo/releases/tag/v0.16.0-3",
            "https://github.com/leehack/litert-lm-native/releases/tag/v9.0.0",
        ):
            result["release"]["url"] = wrong_url
            with self.assertRaisesRegex(ValueError, "exact transaction"):
                validate_published_result(
                    result,
                    manifest=self.manifest(),
                    correlation_id="valid",
                    repository="leehack/litert-lm-native",
                    release_tag="v0.16.0-3",
                    upstream_tag="v0.16.0",
                    upstream_commit=UPSTREAM,
                    compatibility_tag="v0.16.0",
                    native_commit=NATIVE,
                    candidate_artifact="candidate",
                    release_metadata=metadata,
                )
        result["release"]["url"] = canonical_url
        result["correlationId"] = "wrong"
        with self.assertRaisesRegex(ValueError, "exact transaction"):
            validate_published_result(
                result,
                manifest=self.manifest(),
                correlation_id="valid",
                repository="leehack/litert-lm-native",
                release_tag="v0.16.0-3",
                upstream_tag="v0.16.0",
                upstream_commit=UPSTREAM,
                compatibility_tag="v0.16.0",
                native_commit=NATIVE,
                candidate_artifact="candidate",
                release_metadata=metadata,
            )
        result["correlationId"] = "valid"
        result["workflow"]["url"] = "https://example.invalid/run/42"
        with self.assertRaisesRegex(ValueError, "workflow URL"):
            validate_published_result(
                result,
                manifest=self.manifest(),
                correlation_id="valid",
                repository="leehack/litert-lm-native",
                release_tag="v0.16.0-3",
                upstream_tag="v0.16.0",
                upstream_commit=UPSTREAM,
                compatibility_tag="v0.16.0",
                native_commit=NATIVE,
                candidate_artifact="candidate",
                release_metadata=metadata,
            )

    def device_transaction(self):
        tag = "v0.16.0-3"
        ios_archive = f"litert-lm-native-runtime-ios-arm64-{tag}.tar.gz"
        evidence = receipt()
        validation_args = dict(
            manifest=self.manifest(),
            correlation_id="device-42",
            repository="leehack/litert-lm-native",
            release_tag=tag,
            upstream_tag="v0.16.0",
            upstream_commit=UPSTREAM,
            compatibility_tag="v0.16.0",
            native_commit=NATIVE,
            candidate_artifact=f"release-candidate-{tag}-device-42",
        )
        build_args = dict(
            validation_args,
            run_id=42,
            run_attempt=1,
            run_url="https://github.com/leehack/litert-lm-native/actions/runs/42",
            approval="publish",
            outcome="validated-for-publication",
        )
        digests = {
            "manifest.json": evidence["manifestSha256"],
            "SHA256SUMS": "sha256:" + "c" * 64,
            ios_archive: evidence["iosArm64ArchiveSha256"],
        }
        draft = dict(
            id=7,
            html_url="https://example.invalid/release/7",
            tag_name=tag,
            target_commitish=NATIVE,
            name=f"LiteRT-LM {tag}",
            prerelease=True,
            draft=True,
            body=release_notes(
                release_tag=tag,
                upstream_tag="v0.16.0",
                upstream_commit=UPSTREAM,
                compatibility_tag="v0.16.0",
                native_commit=NATIVE,
                correlation_id="device-42",
                workflow_run_id=42,
            ),
            assets=[dict(name=name, digest=digest) for name, digest in digests.items()],
        )
        original = build_result(
            **dict(
                build_args,
                approval="prepare-only",
                outcome="prepared",
                run_id=41,
                run_url="https://github.com/leehack/litert-lm-native/actions/runs/41",
            )
        )
        preparation = dict(
            source=dict(
                runId=41, runAttempt=1, artifactId=7, digest="sha256:" + "d" * 64
            ),
            result=original,
            payloadDigests={
                "manifest.json": digests["manifest.json"],
                "SHA256SUMS": digests["SHA256SUMS"],
                f"release/{ios_archive}": digests[ios_archive],
                "release-result.json": "sha256:" + "e" * 64,
            },
        )
        return validation_args, build_args, draft, preparation, evidence

    def test_device_receipt_is_recorded_and_verified_on_readback(self):
        validation_args, build_args, draft, preparation, evidence = (
            self.device_transaction()
        )
        result = build_result(
            **build_args,
            release_metadata=draft,
            preparation=preparation,
            device_evidence=evidence,
        )
        self.assertEqual(result["validation"]["iosGpuDeviceEvidence"], evidence)
        metadata = dict(draft, draft=False)
        validate_published_result(
            result,
            **validation_args,
            release_metadata=metadata,
            device_evidence=evidence,
        )
        for tampered in (None, dict(evidence, device="iphone16pro-18-3")):
            altered = copy.deepcopy(result)
            if tampered is None:
                del altered["validation"]["iosGpuDeviceEvidence"]
            else:
                altered["validation"]["iosGpuDeviceEvidence"] = tampered
            with (
                self.subTest(tampered=tampered),
                self.assertRaisesRegex(ValueError, "exact transaction"),
            ):
                validate_published_result(
                    altered,
                    **validation_args,
                    release_metadata=metadata,
                    device_evidence=evidence,
                )

    def test_device_receipt_digest_checks_each_source(self):
        _, build_args, draft, preparation, evidence = self.device_transaction()
        for field in ("manifestSha256", "iosArm64ArchiveSha256"):
            altered = {**evidence, field: "sha256:" + "f" * 64}
            for source in (dict(preparation=preparation), dict(release_metadata=draft)):
                with (
                    self.subTest(field=field, source=list(source)),
                    self.assertRaisesRegex(ValueError, field),
                ):
                    build_result(**build_args, **source, device_evidence=altered)

    def test_device_receipt_cli_build_and_validate(self):
        validation_args, build_args, draft, preparation, evidence = (
            self.device_transaction()
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, metadata, prepared, result = (
                root / name
                for name in (
                    "manifest.json",
                    "metadata.json",
                    "promotion.json",
                    "result.json",
                )
            )
            manifest.write_text(json.dumps(validation_args["manifest"]))
            metadata.write_text(json.dumps(draft))
            prepared.write_text(json.dumps(preparation))
            shared = [
                "--manifest",
                str(manifest),
                "--release-metadata",
                str(metadata),
                "--correlation-id",
                validation_args["correlation_id"],
                "--repository",
                validation_args["repository"],
                "--release-tag",
                validation_args["release_tag"],
                "--upstream-tag",
                validation_args["upstream_tag"],
                "--upstream-commit",
                UPSTREAM,
                "--compatibility-tag",
                validation_args["compatibility_tag"],
                "--native-commit",
                NATIVE,
                "--candidate-artifact",
                validation_args["candidate_artifact"],
                "--ios-gpu-device-evidence",
                json.dumps(evidence),
            ]
            scripts = Path(__file__).parent
            created = subprocess.run(
                [
                    sys.executable,
                    str(scripts / "release_result.py"),
                    *shared,
                    "--output",
                    str(result),
                    "--run-id",
                    "42",
                    "--run-attempt",
                    "1",
                    "--run-url",
                    build_args["run_url"],
                    "--approval",
                    "publish",
                    "--outcome",
                    "validated-for-publication",
                    "--preparation",
                    str(prepared),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(created.returncode, 0, created.stderr)
            self.assertEqual(
                json.loads(result.read_text())["validation"]["iosGpuDeviceEvidence"],
                evidence,
            )
            metadata.write_text(json.dumps(dict(draft, draft=False)))
            checked = subprocess.run(
                [
                    sys.executable,
                    str(scripts / "validate_release_result.py"),
                    *shared,
                    "--result",
                    str(result),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_release_json_errors_are_clean_and_actionable(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            malformed = root / "malformed.json"
            malformed.write_text("{", encoding="utf-8")
            non_utf8 = root / "non-utf8.json"
            non_utf8.write_bytes(b"\xff")
            missing = root / "missing.json"
            for path in (malformed, non_utf8, missing):
                with self.subTest(path=path.name):
                    with self.assertRaisesRegex(
                        ValueError, "release manifest must be valid UTF-8 JSON"
                    ):
                        load_json_object(path, label="release manifest")

            output = root / "result.json"
            with patch(
                "sys.argv",
                [
                    "release_result.py",
                    "--manifest",
                    str(malformed),
                    "--correlation-id",
                    "valid",
                    "--repository",
                    "leehack/litert-lm-native",
                    "--run-id",
                    "42",
                    "--run-attempt",
                    "1",
                    "--run-url",
                    "https://github.com/leehack/litert-lm-native/actions/runs/42",
                    "--approval",
                    "publish",
                    "--outcome",
                    "validated-for-publication",
                    "--release-tag",
                    "v0.16.0-3",
                    "--upstream-tag",
                    "v0.16.0",
                    "--upstream-commit",
                    UPSTREAM,
                    "--compatibility-tag",
                    "v0.16.0",
                    "--native-commit",
                    NATIVE,
                    "--candidate-artifact",
                    "candidate",
                    "--output",
                    str(output),
                ],
            ):
                with self.assertRaisesRegex(
                    SystemExit, "release manifest must be valid UTF-8 JSON"
                ):
                    main()


if __name__ == "__main__":
    unittest.main()
