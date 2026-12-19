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


def fresh_cache_contract_violations(patch: str) -> list[str]:
    """Return the fresh-cache rules the weight_cache.cc postimage hunks break."""
    section = patch.split("diff --git a/tflite/delegates/xnnpack/weight_cache.h", 1)[0]
    postimage = "\n".join(
        line[1:] for line in section.splitlines()
        if line[:1] in "+ " and not line.startswith("+++"))
    violations = []
    guarded = re.search(
        r"^#if defined\(__linux__\) && !defined\(__ANDROID__\)\n(.*?)^#endif$",
        postimage, re.MULTILINE | re.DOTALL)
    if guarded is None:
        return ["fresh cache open is not limited to non-Android Linux"]
    if postimage.count("O_EXCL") != guarded.group(1).count("O_EXCL"):
        violations.append("O_EXCL escapes the non-Android Linux guard")
    if "O_CREAT | O_EXCL | O_RDWR" not in guarded.group(1):
        violations.append("fresh cache is not opened with O_CREAT | O_EXCL | O_RDWR")
    if not re.search(r"if \(!created_empty\) \{\s*XNNPACK_RETURN_CHECK\(errno == EEXIST,",
                     guarded.group(1)):
        violations.append("an O_EXCL failure other than EEXIST falls back to O_TRUNC")
    if not re.search(r"if \(!created_empty\) \{\s*fd = FileDescriptor::Open\("
                     r"file_path_\.c_str\(\), O_CREAT \| O_TRUNC \| O_RDWR,",
                     postimage[guarded.end():]):
        violations.append("an existing cache is no longer reopened with O_TRUNC")
    if not re.search(r"if \(needs_truncate\) \{\s*XNNPACK_RETURN_CHECK\(fd_\.Truncate\(0\)",
                     postimage):
        violations.append("Truncate(0) is not guarded by needs_truncate")
    if "return builder_.Start(safe_path, file_descriptor_, !created_empty);" not in postimage:
        violations.append("StartBuild does not skip truncation only for a created cache")
    if "return Start(path, fd, /*needs_truncate=*/true);" not in postimage:
        violations.append("caller-supplied descriptors no longer truncate")
    return violations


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

    def test_patch_limits_the_fresh_open_to_new_linux_caches(self) -> None:
        patch = (REPO / PATCH_PATH).read_text(encoding="utf-8")
        self.assertEqual(fresh_cache_contract_violations(patch), [])
        mutations = {
            "applies O_EXCL on Android": (
                "+#if defined(__linux__) && !defined(__ANDROID__)", "+#if defined(__linux__)"),
            "drops the EEXIST check": (
                "+      XNNPACK_RETURN_CHECK(errno == EEXIST, \"could not open file ('%s'): %s.\",\n"
                "+                           file_path_.c_str(), strerror(errno));\n",
                ""),
            "always truncates": (
                "+  if (needs_truncate) {\n"
                "+    XNNPACK_RETURN_CHECK(fd_.Truncate(0), \"could not truncate weight cache.\");\n"
                "+  }\n",
                "+    XNNPACK_RETURN_CHECK(fd_.Truncate(0), \"could not truncate weight cache.\");\n"),
            "ignores whether the cache was created": (
                "!created_empty);", "false);"),
            "skips truncation for caller descriptors": (
                "/*needs_truncate=*/true);", "/*needs_truncate=*/false);"),
        }
        for name, (old, new) in mutations.items():
            with self.subTest(name):
                self.assertEqual(patch.count(old), 1, old)
                self.assertNotEqual(
                    fresh_cache_contract_violations(patch.replace(old, new)), [])

    def test_manifest_attributes_the_patched_cache_sources(self) -> None:
        patch = (REPO / PATCH_PATH).read_bytes()
        headers = re.findall(rb"^diff --git a/(\S+) b/\1$", patch, re.MULTILINE)
        self.assertEqual([path.decode() for path in headers], list(SOURCES))
        records = fresh_cache_patch_manifest("v0.21.0")
        self.assertEqual([record for record in source_patch_manifest("v0.21.0")
                          if record["id"] == "litert-xnnpack-fresh-cache"], records)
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
