from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import android_gpu_safety_patch
import build_upstream_runtime as build
from asr_overlap_patch import source_patch_manifest, source_sha256
from prebuilt_overrides import prebuilt_overrides
from xnnpack_pf32_sme2_patch import XNNPACK_COMMIT


class V020DecisionsTest(unittest.TestCase):
    def test_git_format_carries_apply_inside_owner_checkout(self) -> None:
        before = b"context\nupstream\n"
        after = b"context\npatched\n"
        hashes = source_sha256(before), source_sha256(after)
        names_and_appliers = (
            (build, "c/c_api_internal.h", build.patch_stream_finish_reason,
             {"FINISH_REASON_SOURCES": {"c/c_api_internal.h": hashes}}),
            (build, "runtime/core/tasks.cc", build.patch_stream_usage,
             {"USAGE_SOURCES": {"runtime/core/tasks.cc": hashes}}),
            (android_gpu_safety_patch, "c/engine.cc", android_gpu_safety_patch.apply,
             {"SOURCES": {"c/engine.cc": hashes}}),
        )
        with tempfile.TemporaryDirectory() as temp:
            owner = Path(temp)
            subprocess.run(["git", "init", "--quiet", str(owner)], check=True)
            source_root = owner / ".tmp" / "litert-build" / "LiteRT-LM-v0.20.2"
            patch_file = owner / "carry.patch"
            for module, name, apply, identities in names_and_appliers:
                with self.subTest(source=name):
                    source = source_root / name
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_bytes(before)
                    patch_file.write_bytes((
                        f"diff --git a/{name} b/{name}\n"
                        f"--- a/{name}\n+++ b/{name}\n"
                        "@@ -1,2 +1,2 @@\n context\n-upstream\n+patched\n"
                    ).encode())
                    patch_attr = (
                        "PATCH_PATH" if module is not build
                        else "USAGE_PATCH_PATH" if apply is build.patch_stream_usage
                        else "FINISH_REASON_PATCH_PATH")
                    with patch.multiple(module, **{patch_attr: str(patch_file)}, **identities):
                        apply(source_root, "v0.20.2")
                    self.assertEqual(source.read_bytes(), after)
                    self.assertFalse((owner / name).exists())

    def test_manifest_keeps_audited_carries_with_new_source_identities(self) -> None:
        previous = source_patch_manifest("v0.19.1")
        records = source_patch_manifest("v0.20.2")
        self.assertEqual(len(records), 56)
        self.assertEqual(previous, [])
        recorded = source_patch_manifest("v0.20.0")
        self.assertEqual(sum(item["id"] == "litert-stage-spatial-tensors" for item in recorded), 4)
        self.assertEqual({r["id"] for r in records}, {
            "asr-untimed-overlap", "stream-finish-reason", "android-qwen3-gpu-safety",
            "xnnpack-pf32-sme2", "xnnpack-pqs8-qc4w-sme2",
            "huggingface-token-bytes",
            "android-automatic-gpu", "litert-xnnpack-fresh-cache", "npu-placement-observation",
            "stream-usage", "npu-resolved-settings", "litert-opencl-device-record",
            "litert-windows-anonymous-mmap",
            "litert-windows-mmap-handle",
        })
        self.assertEqual(len({(r["id"], r["source"]) for r in records}), len(records))
        by_id = {r["id"]: r for r in records}
        self.assertNotIn("windows-ml-drift-vulkan-version", by_id)
        for patch_id in (
            "android-qwen3-gpu-safety", "huggingface-token-bytes",
            "stream-finish-reason",
            "android-automatic-gpu", "litert-xnnpack-fresh-cache", "npu-placement-observation",
        ):
            self.assertTrue(by_id[patch_id]["path"].endswith("_v020.patch"))
        self.assertEqual(
            by_id["asr-untimed-overlap"]["path"], "native/bridge/asr_untimed_overlap_v019.patch",
        )
        self.assertEqual(by_id["stream-usage"]["path"], "native/bridge/stream_usage_v0201.patch")
        self.assertEqual(
            by_id["litert-opencl-device-record"]["path"],
            "native/bridge/litert_opencl_device_record_v0201.patch")
        self.assertEqual(
            by_id["litert-windows-anonymous-mmap"]["path"],
            "native/bridge/litert_windows_anonymous_mmap_v0201.patch")
        self.assertEqual(
            by_id["litert-windows-mmap-handle"]["path"],
            "native/bridge/litert_windows_mmap_handle_v0201.patch")
        self.assertEqual(XNNPACK_COMMIT, "d89ef6669a14db203b3b7935b1b3862cb63fb6df")
        self.assertEqual(prebuilt_overrides("v0.19.1"), ())
        with self.assertRaisesRegex(RuntimeError, "no explicit decision"):
            source_patch_manifest("v0.20.3")

    def test_v0201_terminal_carry_inventory(self) -> None:
        fixture = Path(__file__).parent / "fixtures/source_patches_v0201.json"
        records = source_patch_manifest("v0.20.1")
        self.assertEqual(records, json.loads(fixture.read_text(encoding="utf-8")))
        self.assertEqual(len(records), 57)
        retired, = (record for record in records if record["id"] == "windows-engine-fd")
        self.assertEqual(retired["source"], "c/engine.cc")
        self.assertEqual(retired["preimageSha256Lf"],
                         "ff7f6fa7bb692c4bf5cc90c8a5c1f1f10aef74a92a33244a971ad02faf9d540e")
        self.assertEqual(retired["postimageSha256Lf"],
                         "c6371431aa7d7d95a2ec0ec1a317be83efd5ae4513f14dd46c51fb0c15816b30")
