#!/usr/bin/env python3
"""Validate the physical iOS GPU receipt and its candidate payload digests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from publication_state import DIGEST_RE
from release_version_policy import FULL_COMMIT_RE, parse_release_tag

MIN_IOS_GPU_PASSED_CASES = 17
REQUIRED_IOS_GPU_PROFILE = "chat-litert-gpu"

DEVICE_RE = re.compile(r"^iphone(?!os|simulator)[a-z0-9]+-[0-9]+-[0-9]+(?:-[0-9]+)?$")
SESSION_RE = re.compile(
    r"^session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
PATTERN_FIELDS = {
    "device": DEVICE_RE,
    "sessionId": SESSION_RE,
    "consumerCommit": FULL_COMMIT_RE,
    "manifestSha256": DIGEST_RE,
    "iosArm64ArchiveSha256": DIGEST_RE,
}
FIELDS = {*PATTERN_FIELDS, "profile", "passedCases", "totalCases"}


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("iOS GPU evidence JSON contains duplicate keys")
    return result


def parse_ios_gpu_evidence(value: str | dict) -> dict:
    if isinstance(value, str):
        try:
            value = json.loads(value, object_pairs_hook=_unique_object)
        except (json.JSONDecodeError, RecursionError):
            raise ValueError("iOS GPU evidence must be valid JSON") from None
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise ValueError("iOS GPU evidence requires the exact receipt fields")
    for key, pattern in PATTERN_FIELDS.items():
        field = value[key]
        if not isinstance(field, str) or not pattern.fullmatch(field):
            raise ValueError(f"invalid iOS GPU evidence {key}")
    profile = value["profile"]
    if not isinstance(profile, str) or profile != REQUIRED_IOS_GPU_PROFILE:
        raise ValueError("iOS GPU evidence profile must be chat-litert-gpu")
    passed = value["passedCases"]
    total = value["totalCases"]
    if type(passed) is not int or passed < MIN_IOS_GPU_PASSED_CASES:
        raise ValueError(
            f"iOS GPU evidence passedCases must be an integer of at least {MIN_IOS_GPU_PASSED_CASES}"
        )
    if type(total) is not int or total != passed:
        raise ValueError("iOS GPU evidence totalCases must equal passedCases")
    return value


def validate_evidence_policy(env: dict[str, str]) -> dict | None:
    try:
        release = parse_release_tag(env.get("RELEASE_TAG", ""))
    except ValueError:
        raise ValueError("invalid RELEASE_TAG for iOS GPU evidence policy") from None
    if release.legacy:
        raise ValueError("legacy RELEASE_TAG is not eligible for release dispatch")
    stable = release.channel == "stable"
    if stable != bool(env.get("UPSTREAM_TAG", "").strip()):
        raise ValueError("RELEASE_TAG channel must match UPSTREAM_TAG presence")

    approval = env.get("PUBLICATION_APPROVAL")
    source = env.get("CANDIDATE_SOURCE")
    raw = env.get("IOS_GPU_DEVICE_EVIDENCE")
    if approval == "prepare-only":
        if source or raw:
            raise ValueError(
                "prepare-only requires empty CANDIDATE_SOURCE and IOS_GPU_DEVICE_EVIDENCE"
            )
        return None
    if approval != "publish":
        raise ValueError("invalid PUBLICATION_APPROVAL for iOS GPU evidence policy")
    if not source and (stable or raw):
        raise ValueError(
            "CANDIDATE_SOURCE is required for stable publication or iOS GPU evidence"
        )
    if stable and not raw:
        raise ValueError("IOS_GPU_DEVICE_EVIDENCE is required for stable publication")
    return parse_ios_gpu_evidence(raw) if raw else None


def ios_arm64_archive_name(release_tag: str) -> str:
    return f"litert-lm-native-runtime-ios-arm64-{release_tag}.tar.gz"


def verify_ios_gpu_evidence(
    value: str | dict,
    *,
    manifest: dict,
    candidate_dir: Path,
    payload_digests: dict[str, str] | None = None,
) -> dict:
    evidence = parse_ios_gpu_evidence(value)
    ios_devices = [
        platform
        for platform in manifest.get("platforms", [])
        if platform.get("platform") == "ios" and platform.get("arch") == "arm64"
    ]
    if len(ios_devices) != 1:
        raise ValueError("iOS GPU evidence requires exactly one ios/arm64 platform")
    archive = ios_devices[0].get("releaseAsset")
    if (
        archive != ios_arm64_archive_name(manifest["release"]["tag"])
        or Path(archive).name != archive
        or "\\" in archive
    ):
        raise ValueError("invalid ios/arm64 releaseAsset for iOS GPU evidence")
    release_dir = candidate_dir / "release"
    if candidate_dir.is_symlink() or release_dir.is_symlink():
        raise ValueError("iOS GPU evidence requires regular candidate payloads")
    actual = {}
    for relative in ("manifest.json", f"release/{archive}"):
        path = candidate_dir / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError("iOS GPU evidence requires regular candidate payloads")
        digest = hashlib.sha256()
        with path.open("rb") as payload:
            for chunk in iter(lambda: payload.read(1024 * 1024), b""):
                digest.update(chunk)
        actual[relative] = "sha256:" + digest.hexdigest()
    if evidence["manifestSha256"] != actual["manifest.json"]:
        raise ValueError("iOS GPU evidence manifestSha256 digest mismatch")
    if evidence["iosArm64ArchiveSha256"] != actual[f"release/{archive}"]:
        raise ValueError("iOS GPU evidence iosArm64ArchiveSha256 digest mismatch")
    if payload_digests is not None and any(
        payload_digests.get(relative) != digest for relative, digest in actual.items()
    ):
        raise ValueError("iOS GPU evidence candidate inventory digest mismatch")
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-policy", action="store_true", required=True)
    parser.parse_args()
    try:
        validate_evidence_policy(dict(os.environ))
    except ValueError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
