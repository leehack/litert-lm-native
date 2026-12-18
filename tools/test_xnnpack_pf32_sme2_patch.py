from __future__ import annotations

import hashlib
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_upstream_runtime as build
from asr_overlap_patch import source_patch_manifest
from upstream_workspace_fixture import UPSTREAM_WORKSPACE as WORKSPACE
from xnnpack_pf32_sme2_patch import (
    ARCHIVE,
    PATCH_PATH,
    SOURCES,
    TENSORFLOW_REF,
    UPSTREAM_ARCHIVE,
    XNNPACK_COMMIT,
    XNNPACK_SHA256,
    declare_patched_xnnpack,
    verify_patched_xnnpack_archive,
    xnnpack_pf32_patch_manifest,
)

REPO = Path(__file__).resolve().parents[1]
PATCH = (REPO / PATCH_PATH).read_text(encoding="utf-8")

class XnnpackPf32Sme2PatchTest(unittest.TestCase):
    def test_patch_restores_only_the_previous_pf32_sme2_kernels(self) -> None:
        files = re.findall(r"^diff --git a/(\S+) b/\1$", PATCH, re.MULTILINE)
        self.assertEqual(files, list(SOURCES))
        self.assertEqual(re.findall(r"^--- a/(\S+)$", PATCH, re.MULTILINE), files)
        self.assertEqual(re.findall(r"^\+\+\+ b/(\S+)$", PATCH, re.MULTILINE), files)
        self.assertNotRegex(PATCH, r"(?m)^index ")
        sections = dict(zip(files, re.split(r"(?m)^diff --git .*\n", PATCH)[1:]))

        def changed(section: str, sign: str) -> list[str]:
            return re.findall(rf"^\{sign}(?!\{sign}\{sign} )(.*)$", section, re.MULTILINE)

        config = sections["src/configs/gemm-config.c"]
        self.assertEqual(len(re.findall(r"^@@ ", config, re.MULTILINE)), 1)
        self.assertEqual([line.replace("_sme2;", "_sme;") for line in changed(config, "-")],
                         changed(config, "+"))
        self.assertIn("xnn_pf32_igemm_minmax_ukernel_32x32__neonsme2", config)
        kernels = "".join(sections[name] for name in files[1:])
        added, removed = "\n".join(changed(kernels, "+")), "\n".join(changed(kernels, "-"))
        for previous in ("kai_run_matmul_clamp_f32_f32_f32p2vlx1b_1x16vl_sme2_mla(",
                         "kai_run_matmul_clamp_f32_f32p2vlx1_f32p2vlx1biasf32_sme2_mopa(",
                         "kai_run_lhs_pack_f32p2vlx1_f32_sme(",
                         "kai_get_lhs_packed_size_lhs_pack_f32p2vlx1_f32_sme(",
                         "kai_get_lhs_packed_offset_lhs_pack_f32p2vlx1_f32_sme("):
            self.assertIn(previous, added)
        for current in ("kai_matmul_clamp_f32_f32_f32p4vsx1bf32_1x32vs_sme2_mla()",
                        "kai_matmul_clamp_f32_f32p4vsx1_f32p4vsx1bf32_8vsx8vs_sme2_mopa()",
                        "kai_matmul_pack_lhs_mxk_x32p4vsx1_x32_sme()"):
            self.assertIn(current, removed)
            self.assertNotIn(current, added)
        self.assertNotIn("Copyright", added + removed)

    def test_workspace_appends_the_owner_patches_to_the_upstream_xnnpack_declaration(self) -> None:
        self.assertEqual(WORKSPACE.count(UPSTREAM_ARCHIVE), 1)
        patched = declare_patched_xnnpack(WORKSPACE)
        self.assertEqual(declare_patched_xnnpack(patched), patched)
        self.assertEqual(patched.replace(ARCHIVE, UPSTREAM_ARCHIVE, 1), WORKSPACE)
        self.assertEqual(patched.count('name = "XNNPACK"'), 1)
        self.assertIn(
            '    patches = [\n'
            '        "@//third_party/xnnpack:windows_arm64.patch",\n'
            '        "@//bridge:xnnpack_pf32_sme2.patch",\n'
            '        "@//bridge:xnnpack_pqs8_qc4w_sme2.patch",\n'
            '    ],\n', patched)
        self.assertEqual(patched.count('patch_args = ["-p1"],'), 1)
        for expected in (f'sha256 = "{XNNPACK_SHA256}"',
                         f'strip_prefix = "XNNPACK-{XNNPACK_COMMIT}"',
                         f'"https://github.com/google/XNNPACK/archive/{XNNPACK_COMMIT}.zip"'):
            self.assertIn(expected, ARCHIVE)
        build_file = (REPO / "native/bridge/BUILD.bazel").read_text(encoding="utf-8")
        for patch_name in ("xnnpack_pf32_sme2.patch", "xnnpack_pqs8_qc4w_sme2.patch"):
            self.assertIn(f'"{patch_name}"', build_file)
        verify_patched_xnnpack_archive(patched, "v0.20.2")

    def test_workspace_declaration_fails_closed(self) -> None:
        patched = declare_patched_xnnpack(WORKSPACE)
        cases = (
            (WORKSPACE.replace(TENSORFLOW_REF, "0" * 40), "TensorFlow pin changed"),
            (WORKSPACE.replace(UPSTREAM_ARCHIVE, ""), "Unexpected XNNPACK archive"),
            (WORKSPACE.replace(XNNPACK_SHA256, "0" * 64), "Unexpected XNNPACK archive"),
            (WORKSPACE.replace("windows_arm64.patch", "other.patch"), "Unexpected XNNPACK archive"),
            (WORKSPACE + UPSTREAM_ARCHIVE, "Unexpected XNNPACK archive"),
            (patched.replace('        "@//bridge:xnnpack_pqs8_qc4w_sme2.patch",\n', ""),
             "Unexpected XNNPACK archive"),
        )
        for text, message in cases:
            with self.subTest(message=message, text=text[-80:]), self.assertRaisesRegex(RuntimeError, message):
                declare_patched_xnnpack(text)
        for text in (WORKSPACE, patched + UPSTREAM_ARCHIVE,
                     patched.replace(XNNPACK_SHA256, "0" * 64)):
            with self.subTest(verify=text[-60:]), self.assertRaisesRegex(
                    RuntimeError, "Unexpected XNNPACK archive"):
                verify_patched_xnnpack_archive(text, "v0.20.2")

    def test_postimage_check_reads_every_source_in_the_bazel_external_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output_base = Path(temp)
            source_root = output_base / "execroot" / "litert_lm"
            (source_root / "bazel-out").mkdir(parents=True)
            repository = output_base / "external" / "XNNPACK"
            digest = hashlib.sha256(b"patched\n").hexdigest()
            fake = {"a.c": ("0" * 64, digest), "b/c.c": ("0" * 64, digest)}
            fake = {name: postimage for name, (_, postimage) in fake.items()}
            with patch.object(build, "xnnpack_postimages", return_value=fake):
                with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                    build.verify_xnnpack_postimages(source_root)
                for name in fake:
                    (repository / name).parent.mkdir(parents=True, exist_ok=True)
                    (repository / name).write_bytes(b"patched\r\n")
                build.verify_xnnpack_postimages(source_root)
                (repository / "b/c.c").write_bytes(b"unpatched\n")
                with self.assertRaisesRegex(RuntimeError, "postimage mismatch"):
                    build.verify_xnnpack_postimages(source_root)

    def test_manifest_records_each_xnnpack_source_before_the_qc4w_opt_out(self) -> None:
        records = [r for r in source_patch_manifest("v0.20.2")
                   if r["id"] == "xnnpack-pf32-sme2"]
        self.assertEqual(records[-len(SOURCES):], xnnpack_pf32_patch_manifest("v0.20.2"))
        patch_sha256 = hashlib.sha256((REPO / PATCH_PATH).read_bytes()).hexdigest()
        for record, (source, hashes) in zip(records[-len(SOURCES):], SOURCES.items()):
            self.assertEqual(record["id"], "xnnpack-pf32-sme2")
            self.assertEqual(record["path"], PATCH_PATH)
            self.assertEqual(record["sha256"], patch_sha256)
            self.assertEqual(record["source"], f"XNNPACK@{XNNPACK_COMMIT}/{source}")
            self.assertEqual((record["preimageSha256Lf"], record["postimageSha256Lf"]), hashes)
        self.assertNotIn("xnnpack-pf32-sme2", {r["id"] for r in source_patch_manifest("v0.18.0")})

if __name__ == "__main__":
    unittest.main()
