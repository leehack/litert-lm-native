import hashlib
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from asr_overlap_patch import source_patch_manifest, source_sha256
from build_upstream_runtime import litert_patch_list
from litert_source_pins import LITERT_REF
from source_patch_utils import apply_source_patch

REPO = Path(__file__).resolve().parents[1]
PATCH = REPO / "native/bridge/litert_windows_anonymous_mmap_v0201.patch"
SOURCE = "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc"
CARRY_ID = "litert-windows-anonymous-mmap"
PREIMAGE = "7bb0fff8a448802c0571b166b0412719be2593a8451940305cd8c43d3c87bbbf"
POSTIMAGE = "3cf825a59ea3710c04ed3ee23dcd9fd8c9afeebc5e6dc32a64d2dedc593265b1"


def has_guarded_anonymous_mapping(source: str) -> bool:
    return source.count("CreateFileMappingA(") == 1 and re.search(
        r"^#if defined\(_WIN32\)\n(?:(?!^#).)*?"
        r"CreateFileMappingA\([^;]*, /\*lpName=\*/nullptr\);",
        source, re.MULTILINE | re.DOTALL,
    ) is not None


def patch_postimage(patch: str) -> str:
    return "\n".join(
        line[1:] if line[:1] in "+ " and not line.startswith("+++") else "#"
        for line in patch.splitlines() if not line.startswith("-")
    )


class WindowsAnonymousMmapPatchTest(unittest.TestCase):
    def test_patch_keeps_the_anonymous_mapping_in_the_windows_branch(self) -> None:
        patch = PATCH.read_text(encoding="utf-8")
        self.assertEqual(
            re.findall(r"^diff --git .+$", patch, re.MULTILINE),
            [f"diff --git a/{SOURCE} b/{SOURCE}"],
        )
        self.assertTrue(has_guarded_anonymous_mapping(patch_postimage(patch)))

    def test_contract_rejects_names_and_missing_guard(self) -> None:
        patch = PATCH.read_text(encoding="utf-8")
        for old, new in (
            ("/*lpName=*/nullptr", "/*lpName=*/name.c_str()"),
            ("/*lpName=*/nullptr", '/*lpName=*/""'),
            ("#if defined(_WIN32)", "#if defined(__linux__)"),
        ):
            with self.subTest(replacement=new):
                self.assertEqual(patch.count(old), 1)
                self.assertFalse(has_guarded_anonymous_mapping(patch_postimage(patch.replace(old, new))))

    def test_bazel_patch_list_and_export_include_the_carry(self) -> None:
        self.assertIn(f'"@//bridge:{PATCH.name}"', litert_patch_list())
        bridge_build = PATCH.with_name("BUILD.bazel").read_text(encoding="utf-8")
        exports = bridge_build.partition("exports_files([")[2].partition("])")[0]
        self.assertIn(f'"{PATCH.name}"', exports)

    def test_manifest_records_the_pinned_litert_source(self) -> None:
        records = [record for record in source_patch_manifest("v0.20.1")
                   if record["id"] == CARRY_ID]
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["path"], PATCH.relative_to(REPO).as_posix())
        self.assertEqual(record["source"], f"LiteRT@{LITERT_REF}/{SOURCE}")
        self.assertEqual(record["sha256"], hashlib.sha256(PATCH.read_bytes()).hexdigest())
        self.assertEqual(record["preimageSha256Lf"], PREIMAGE)
        self.assertEqual(record["postimageSha256Lf"], POSTIMAGE)
        self.assertIn("Windows", record["scope"])

    @unittest.skipUnless(os.environ.get("LITERT_WINDOWS_ANONYMOUS_MMAP_SOURCE"),
                         "set LITERT_WINDOWS_ANONYMOUS_MMAP_SOURCE to the pinned LiteRT source root")
    def test_real_litert_source_preimage_and_postimage(self) -> None:
        source = Path(os.environ["LITERT_WINDOWS_ANONYMOUS_MMAP_SOURCE"]) / SOURCE
        with tempfile.TemporaryDirectory(prefix="w154-mmap-") as temp:
            root = Path(temp)
            target = root / SOURCE
            target.parent.mkdir(parents=True)
            shutil.copyfile(source, target)
            self.assertEqual(source_sha256(target.read_bytes()), PREIMAGE)
            self.assertFalse(has_guarded_anonymous_mapping(target.read_text(encoding="utf-8")))
            apply_source_patch(root, PATCH)
            self.assertEqual(source_sha256(target.read_bytes()), POSTIMAGE)
            self.assertTrue(has_guarded_anonymous_mapping(target.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
