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
from litert_windows_anonymous_mmap_patch import PATCH_PATH as ANONYMOUS_PATCH_PATH
from litert_windows_mmap_handle_patch import windows_mmap_handle_patch_manifest
from source_patch_utils import apply_source_patch
from test_litert_windows_anonymous_mmap_patch import patch_postimage

REPO = Path(__file__).resolve().parents[1]
PATCH = REPO / "native/bridge/litert_windows_mmap_handle_v0201.patch"
SOURCE = "ml_drift_delegate/delegate/serialization_weight_cache/mmap_handle.cc"
CARRY_ID = "litert-windows-mmap-handle"
PATCH_SHA256 = "e72d7c606ce350ab9bf92143ac3cd4a3ff6ae2f5c3f0bd8e6176bcebf69801c2"
STOCK = "7bb0fff8a448802c0571b166b0412719be2593a8451940305cd8c43d3c87bbbf"
PREIMAGE = "3cf825a59ea3710c04ed3ee23dcd9fd8c9afeebc5e6dc32a64d2dedc593265b1"
POSTIMAGE = "db88eb438a705e4b734ed78ee4539b7231a7a91ee05deeeb86a18a7b3e880a85"

SWAP = """  swap(a.data_, b.data_);
#if defined(_WIN32)
  swap(a.file_mapping_, b.file_mapping_);
#endif  // defined(_WIN32)
}"""
UNMAP = """#if defined(_WIN32)
void MMapHandle::UnMap(uint8_t* data, size_t size,
                       size_t offset_page_adjustment, HANDLE file_mapping) {
  if (data != nullptr) {
    UnmapViewOfFile(data);
  }
  if (file_mapping != nullptr && file_mapping != INVALID_HANDLE_VALUE) {
    CloseHandle(file_mapping);
  }
}
#else   // defined(_WIN32)
void MMapHandle::UnMap(uint8_t* data, size_t size,
                       size_t offset_page_adjustment) {
  if (!data) return;
  munmap(data, size + offset_page_adjustment);"""


def has_windows_handle_lifecycle(source: str) -> bool:
    swap_body = source.partition("void swap(MMapHandle& a, MMapHandle& b) {")[2]
    return swap_body.partition("\n}")[0].endswith(SWAP.removesuffix("\n}")) and UNMAP in source


class WindowsMmapHandlePatchTest(unittest.TestCase):
    def test_patch_changes_only_windows_handle_lifecycle(self) -> None:
        patch = PATCH.read_text(encoding="utf-8")
        self.assertEqual(
            re.findall(r"^diff --git .+$", patch, re.MULTILINE),
            [f"diff --git a/{SOURCE} b/{SOURCE}"],
        )
        self.assertTrue(has_windows_handle_lifecycle(patch_postimage(patch)))

    def test_contract_rejects_handle_lifecycle_mutations(self) -> None:
        source = patch_postimage(PATCH.read_text(encoding="utf-8"))
        self.assertTrue(has_windows_handle_lifecycle(source))
        for old, new in (
            ("  swap(a.file_mapping_, b.file_mapping_);\n", ""),
            ("#if defined(_WIN32)\n  swap", "#if defined(__linux__)\n  swap"),
            ("  if (data != nullptr) {", "  if (!data) return;\n  if (data != nullptr) {"),
            ("    CloseHandle(file_mapping);\n", ""),
            ("file_mapping != nullptr && ", ""),
            (" && file_mapping != INVALID_HANDLE_VALUE", ""),
        ):
            with self.subTest(original=old):
                self.assertEqual(source.count(old), 1)
                self.assertFalse(has_windows_handle_lifecycle(source.replace(old, new)))

    def test_bazel_applies_the_exported_patch_after_anonymous_mapping(self) -> None:
        self.assertIn(
            f'"@//bridge:{Path(ANONYMOUS_PATCH_PATH).name}", "@//bridge:{PATCH.name}"',
            litert_patch_list(),
        )
        bridge_build = PATCH.with_name("BUILD.bazel").read_text(encoding="utf-8")
        exports = bridge_build.partition("exports_files([")[2].partition("])")[0]
        self.assertIn(f'"{PATCH.name}"', exports)

    def test_manifest_chains_the_pinned_litert_source(self) -> None:
        records = source_patch_manifest("v0.20.2")
        anonymous_index = next(
            index for index, record in enumerate(records)
            if record["id"] == "litert-windows-anonymous-mmap"
        )
        self.assertEqual(records[anonymous_index]["postimageSha256Lf"], PREIMAGE)
        self.assertEqual(hashlib.sha256(PATCH.read_bytes()).hexdigest(), PATCH_SHA256)
        self.assertEqual(records[anonymous_index + 1], {
            "id": CARRY_ID,
            "path": PATCH.relative_to(REPO).as_posix(),
            "source": f"LiteRT@{LITERT_REF}/{SOURCE}",
            "sha256": PATCH_SHA256,
            "preimageSha256Lf": PREIMAGE,
            "postimageSha256Lf": POSTIMAGE,
            "scope": "Windows source-built runtimes with an ML Drift weight cache",
        })
        self.assertEqual(source_patch_manifest("v0.19.1"), [])
        self.assertEqual(windows_mmap_handle_patch_manifest("v0.19.1"), [])

    @unittest.skipUnless(os.environ.get("LITERT_WINDOWS_MMAP_HANDLE_SOURCE"),
                         "set LITERT_WINDOWS_MMAP_HANDLE_SOURCE to the pinned LiteRT source root")
    def test_real_litert_source_patch_chain(self) -> None:
        source = Path(os.environ["LITERT_WINDOWS_MMAP_HANDLE_SOURCE"]) / SOURCE
        with tempfile.TemporaryDirectory(prefix="wlit159-source-") as temp:
            root = Path(temp)
            target = root / SOURCE
            target.parent.mkdir(parents=True)
            shutil.copyfile(source, target)
            self.assertEqual(source_sha256(target.read_bytes()), STOCK)
            apply_source_patch(root, REPO / ANONYMOUS_PATCH_PATH)
            self.assertEqual(source_sha256(target.read_bytes()), PREIMAGE)
            self.assertFalse(has_windows_handle_lifecycle(target.read_text(encoding="utf-8")))
            apply_source_patch(root, PATCH)
            self.assertEqual(source_sha256(target.read_bytes()), POSTIMAGE)
            self.assertTrue(has_windows_handle_lifecycle(target.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
