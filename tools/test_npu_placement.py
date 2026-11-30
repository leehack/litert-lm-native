import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NpuPlacementTest(unittest.TestCase):
    def test_scoped_dispatch_contract(self):
        compiler = shutil.which("clang++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        fixture = ROOT / "tests/npu_placement"
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "placement"
            subprocess.run([
                compiler, "-std=c++17", "-pthread", "-Wall", "-Werror", "-D__ANDROID__",
                "-I", str(ROOT / "native"), "-I", str(fixture / "shim"),
                str(ROOT / "native/bridge/npu_placement.cc"), str(fixture / "contract.cc"),
                "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True)
