import unittest
from pathlib import Path

from asr_overlap_patch import source_patch_manifest

INVENTORY = Path(__file__).resolve().parents[1] / "docs/v0210_qualification.md"


class CarryInventoryTest(unittest.TestCase):
    def test_every_v0210_source_carry_is_inventoried(self) -> None:
        section = INVENTORY.read_text(encoding="utf-8").split("## Workaround inventory", 1)[1]
        rows = {line.split("|")[2].strip().strip("`")
                for line in section.splitlines() if line.startswith("| ")}
        carries = {record["id"] for record in source_patch_manifest("v0.21.0")}
        self.assertEqual(len(carries), 16)
        self.assertNotIn("windows-engine-fd", carries | rows)
        self.assertIn("litert-windows-anonymous-mmap", carries)
        self.assertIn("litert-windows-mmap-handle", carries)
        self.assertIn("ml-drift-weights-description-init", carries)
        self.assertIn("litert-gpu-buffer-limit-status", carries)
        self.assertEqual(carries - rows, set())


if __name__ == "__main__":
    unittest.main()
