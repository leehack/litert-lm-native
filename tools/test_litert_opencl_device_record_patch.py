import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from asr_overlap_patch import source_patch_manifest, source_sha256
from litert_opencl_device_record_patch import (
    PATCH_PATH, SOURCES, opencl_device_record_patch_manifest,
)
from litert_source_pins import LITERT_REF

REPO = Path(__file__).resolve().parents[1]
RECORD = '"OpenCL device: name=%s, vendor=%s, type=%s"'


def record_contract_violations(patch: str) -> list[str]:
    """Return the rules the gpu_environment.cc postimage breaks."""
    postimage = "\n".join(
        line[1:] for line in patch.splitlines()
        if line[:1] in "+ " and not line.startswith("+++"))
    violations = []
    if postimage.count(RECORD) != 1:
        violations.append("the record format is not exactly name, vendor, type")
    guarded = re.search(
        r"^#if LITERT_HAS_OPENCL_SUPPORT\nnamespace \{\n(.*?)^\}  // namespace$",
        postimage, re.MULTILINE | re.DOTALL)
    if guarded is None or "LITERT_LOG(LITERT_INFO, " + RECORD not in guarded.group(1):
        violations.append("the record is not built inside the OpenCL guard")
    elif "CL_DEVICE_TYPE" not in guarded.group(1) or "device.id()" not in guarded.group(1):
        violations.append("the type does not come from the created device id")
    created = re.search(
        r'"Created default OpenCL device\."\);\n  \}\n  LogOpenClDevice\(device_\);\n'
        r"  properties_\.is_opencl_available = true;", postimage)
    if created is None:
        violations.append("the record is not logged after either device branch")
    for kind in ("GPU", "CPU", "ACCELERATOR", "CUSTOM", "OTHER"):
        if f'"{kind}"' not in postimage:
            violations.append(f"missing device type {kind}")
    return violations


class LiteRtOpenClDeviceRecordPatchTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("LITERT_OPENCL_DEVICE_RECORD_SOURCE"),
                         "requires the pinned unpatched LiteRT source tree")
    def test_carry_matches_the_pinned_preimage_and_postimage(self) -> None:
        stock = Path(os.environ["LITERT_OPENCL_DEVICE_RECORD_SOURCE"])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path, (preimage, _) in SOURCES.items():
                data = (stock / path).read_bytes()
                self.assertEqual(source_sha256(data), preimage, path)
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes(data)
            subprocess.run(["git", "apply", str(REPO / PATCH_PATH)], cwd=root, check=True)
            for path, (_, postimage) in SOURCES.items():
                self.assertEqual(source_sha256((root / path).read_bytes()), postimage, path)

    def test_patch_logs_one_record_per_created_device_in_the_opencl_guard(self) -> None:
        patch = (REPO / PATCH_PATH).read_text(encoding="utf-8")
        self.assertEqual(record_contract_violations(patch), [])
        mutations = {
            "reorders the fields": (
                '"OpenCL device: name=%s, vendor=%s, type=%s"',
                '"OpenCL device: vendor=%s, name=%s, type=%s"'),
            "drops the type": (
                '"OpenCL device: name=%s, vendor=%s, type=%s"',
                '"OpenCL device: name=%s, vendor=%s"'),
            "logs before the device exists": (
                "+  LogOpenClDevice(device_);\n   properties_.is_opencl_available = true;",
                "   properties_.is_opencl_available = true;\n+  LogOpenClDevice(device_);"),
            "logs outside the OpenCL guard": (
                " #if LITERT_HAS_OPENCL_SUPPORT\n+namespace {", "+namespace {"),
            "reads no device type": ("CL_DEVICE_TYPE", "CL_DEVICE_VENDOR"),
            "never names a GPU": ('return "GPU";', 'return "OTHER";'),
        }
        for name, (old, new) in mutations.items():
            with self.subTest(name):
                self.assertGreaterEqual(patch.count(old), 1, old)
                self.assertNotEqual(
                    record_contract_violations(patch.replace(old, new)), [])

    def test_patch_only_touches_the_gpu_environment_source(self) -> None:
        patch = (REPO / PATCH_PATH).read_bytes()
        headers = re.findall(rb"^diff --git a/(\S+) b/\1$", patch, re.MULTILINE)
        self.assertEqual([path.decode() for path in headers], list(SOURCES))

    def test_manifest_attributes_the_patched_source_and_is_listed(self) -> None:
        patch = (REPO / PATCH_PATH).read_bytes()
        records = opencl_device_record_patch_manifest("v0.20.1")
        listed = source_patch_manifest("v0.20.1")
        first = listed.index(records[0])
        self.assertEqual(listed[first:first + len(records)], records)
        self.assertEqual(len(records), len(SOURCES))
        for record, (path, (preimage, postimage)) in zip(records, SOURCES.items()):
            self.assertEqual(record["id"], "litert-opencl-device-record")
            self.assertEqual(record["path"], PATCH_PATH)
            self.assertEqual(record["source"], f"LiteRT@{LITERT_REF}/{path}")
            self.assertEqual(record["sha256"], hashlib.sha256(patch).hexdigest())
            self.assertEqual(record["preimageSha256Lf"], preimage)
            self.assertEqual(record["postimageSha256Lf"], postimage)
            self.assertIn("Android source-built runtimes", record["scope"])
        self.assertEqual(opencl_device_record_patch_manifest("v0.19.1"), [])


if __name__ == "__main__":
    unittest.main()
