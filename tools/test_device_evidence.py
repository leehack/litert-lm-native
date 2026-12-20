from __future__ import annotations

from itertools import product
import json
from pathlib import Path
import tempfile
import unittest

from candidate_promotion import sha256
from device_evidence import (
    parse_ios_gpu_evidence,
    validate_evidence_policy,
    verify_ios_gpu_evidence,
)

TAG = "v0.17.0"
ARCHIVE = f"litert-lm-native-runtime-ios-arm64-{TAG}.tar.gz"


def receipt(manifest_digest="sha256:" + "a" * 64, archive_digest="sha256:" + "b" * 64):
    return dict(
        device="iphone18pro-27-2",
        profile="chat-litert-gpu",
        passedCases=17,
        totalCases=17,
        sessionId="session-1fb2e549-75e1-4ce7-8c31-0cb07f64ccce",
        consumerCommit="c" * 40,
        manifestSha256=manifest_digest,
        iosArm64ArchiveSha256=archive_digest,
    )


class DeviceEvidenceTest(unittest.TestCase):
    def test_valid_receipt(self):
        for device in (
            "iphone18pro-27-2",
            "iphone17pro-26-5",
            "iphone16pro-18-3",
            "iphonese3-18-3",
        ):
            with self.subTest(device=device):
                evidence = dict(receipt(), device=device)
                self.assertEqual(parse_ios_gpu_evidence(json.dumps(evidence)), evidence)
        expanded = dict(receipt(), passedCases=18, totalCases=18)
        self.assertEqual(parse_ios_gpu_evidence(expanded), expanded)

    def test_invalid_receipts_do_not_echo_input(self):
        valid = receipt()
        invalid = (
            "{",
            "[]",
            json.dumps(valid).replace(
                '"passedCases": 17', '"passedCases": 1, "passedCases": 17'
            ),
            {key: value for key, value in valid.items() if key != "profile"},
            dict(valid, SECRET_TOKEN_XYZ="secret"),
            dict(valid, profile="chat-litert-cpu"),
            dict(valid, passedCases=1),
            dict(valid, passedCases=16, totalCases=16),
            dict(valid, totalCases=18),
            dict(valid, passedCases=True),
            dict(valid, totalCases=True),
            *(
                dict(valid, device=device)
                for device in (
                    "iphonesimulator-27-2",
                    "iphoneos-27-2",
                    "iphoneos17-27-2",
                    "pixel9pro-35",
                    "iphone18pro",
                    "iphone18pro-27-2\n",
                )
            ),
            dict(valid, sessionId="gs://bucket/SECRET_TOKEN_XYZ"),
            dict(valid, consumerCommit="C" * 40),
            dict(valid, consumerCommit="c" * 12),
            dict(valid, manifestSha256="a" * 64),
            dict(valid, iosArm64ArchiveSha256="sha256:" + "B" * 64),
        )
        for index, value in enumerate(invalid):
            with self.subTest(index=index):
                with self.assertRaises(ValueError) as error:
                    parse_ios_gpu_evidence(value)
                self.assertNotIn("SECRET_TOKEN_XYZ", str(error.exception))

    def test_policy_matrix(self):
        evidence = receipt()
        for tag, upstream in (
            (TAG, TAG),
            (f"{TAG}-1", TAG),
            ("g" + "d" * 12, ""),
            ("g" + "d" * 12 + "-1", ""),
        ):
            for approval, source, attached in product(
                ("prepare-only", "publish"), ("", "candidate"), (False, True)
            ):
                env = dict(
                    PUBLICATION_APPROVAL=approval,
                    RELEASE_TAG=tag,
                    UPSTREAM_TAG=upstream,
                    CANDIDATE_SOURCE=source,
                    IOS_GPU_DEVICE_EVIDENCE=json.dumps(evidence) if attached else "",
                )
                with self.subTest(
                    tag=tag, approval=approval, source=source, attached=attached
                ):
                    if approval == "prepare-only":
                        allowed = not source and not attached
                    elif upstream:
                        allowed = bool(source) and attached
                    else:
                        allowed = bool(source) or not attached
                    if allowed:
                        self.assertEqual(
                            validate_evidence_policy(env),
                            evidence if attached else None,
                        )
                    else:
                        with self.assertRaises(ValueError):
                            validate_evidence_policy(env)
        for tag, upstream in (
            (TAG, ""),
            ("g" + "d" * 12, TAG),
            (f"{TAG}-native.1", TAG),
        ):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                validate_evidence_policy(
                    dict(
                        PUBLICATION_APPROVAL="prepare-only",
                        RELEASE_TAG=tag,
                        UPSTREAM_TAG=upstream,
                    )
                )

    def test_binds_exact_files_and_inventory(self):
        manifest = dict(
            release=dict(tag=TAG),
            platforms=[
                dict(platform="ios", arch="arm64", releaseAsset=ARCHIVE),
                dict(platform="ios", arch="arm64-sim"),
            ],
        )
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory)
            manifest_path = candidate / "manifest.json"
            manifest_bytes = json.dumps(manifest).encode()
            manifest_path.write_bytes(manifest_bytes)
            archive_path = candidate / "release" / ARCHIVE
            archive_path.parent.mkdir()
            archive_path.write_bytes(b"exact archive")
            evidence = receipt(sha256(manifest_path), sha256(archive_path))
            digests = {
                "manifest.json": evidence["manifestSha256"],
                f"release/{ARCHIVE}": evidence["iosArm64ArchiveSha256"],
            }

            def verify(payload_digests=digests):
                return verify_ios_gpu_evidence(
                    evidence,
                    manifest=manifest,
                    candidate_dir=candidate,
                    payload_digests=payload_digests,
                )

            self.assertEqual(verify(), evidence)
            self.assertEqual(verify(None), evidence)
            manifest_path.write_bytes(manifest_bytes + b" ")
            with self.assertRaisesRegex(ValueError, "manifestSha256"):
                verify()
            manifest_path.write_bytes(manifest_bytes)
            archive_path.write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError, "iosArm64ArchiveSha256"):
                verify()
            archive_path.write_bytes(b"exact archive")
            for key in digests:
                with (
                    self.subTest(key=key),
                    self.assertRaisesRegex(ValueError, "digest"),
                ):
                    verify({**digests, key: "sha256:" + "d" * 64})
            manifest["platforms"][0]["releaseAsset"] = f"../{ARCHIVE}"
            with self.assertRaisesRegex(ValueError, "releaseAsset"):
                verify()
            manifest["platforms"][0]["releaseAsset"] = ARCHIVE
            manifest["platforms"].append(manifest["platforms"][0])
            with self.assertRaisesRegex(ValueError, "ios/arm64"):
                verify()
            manifest["platforms"].pop()
            real_archive = archive_path.rename(candidate / "real-archive")
            archive_path.symlink_to(real_archive)
            with self.assertRaisesRegex(ValueError, "regular"):
                verify()
            archive_path.unlink()
            real_archive.rename(archive_path)
            real_release = archive_path.parent.rename(candidate / "real-release")
            (candidate / "release").symlink_to(real_release, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "regular"):
                verify()


if __name__ == "__main__":
    unittest.main()
