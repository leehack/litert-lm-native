import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from asr_overlap_patch import source_patch_manifest, source_sha256
from litert_source_pins import LITERT_REF
from litert_xnnpack_fresh_cache_patch import PATCH_PATH, SOURCES, fresh_cache_patch_manifest

REPO = Path(__file__).resolve().parents[1]


class LiteRtXnnpackFreshCachePatchTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("LITERT_XNNPACK_FRESH_CACHE_SOURCE"),
                         "requires the pinned unpatched LiteRT source tree")
    def test_carry_matches_the_pinned_preimages_and_postimages(self) -> None:
        stock = Path(os.environ["LITERT_XNNPACK_FRESH_CACHE_SOURCE"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path, (preimage, _) in SOURCES.items():
                data = (stock / path).read_bytes()
                self.assertEqual(source_sha256(data), preimage, path)
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes(data)
            subprocess.run(
                ["git", "apply", str(REPO / PATCH_PATH)],
                cwd=root, check=True,
            )
            for path, (_, postimage) in SOURCES.items():
                self.assertEqual(source_sha256((root / path).read_bytes()), postimage, path)

    def test_manifest_attributes_the_patched_cache_sources(self) -> None:
        patch = (REPO / PATCH_PATH).read_bytes()
        headers = re.findall(rb"^diff --git a/(\S+) b/\1$", patch, re.MULTILINE)
        self.assertEqual([path.decode() for path in headers], list(SOURCES))
        records = fresh_cache_patch_manifest("v0.20.1")
        self.assertEqual(source_patch_manifest("v0.20.1")[-len(records):], records)
        self.assertEqual(len(records), len(SOURCES))
        for record, (path, (preimage, postimage)) in zip(records, SOURCES.items()):
            self.assertEqual(record["id"], "litert-xnnpack-fresh-cache")
            self.assertEqual(record["path"], PATCH_PATH)
            self.assertEqual(record["source"], f"LiteRT@{LITERT_REF}/{path}")
            self.assertEqual(record["sha256"], hashlib.sha256(patch).hexdigest())
            self.assertEqual(record["preimageSha256Lf"], preimage)
            self.assertEqual(record["postimageSha256Lf"], postimage)
            self.assertIn("Linux source-built runtimes", record["scope"])


if __name__ == "__main__":
    unittest.main()
