"""Qualify the carried ML Drift MMapHandle lifecycle on Windows with MSVC."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from asr_overlap_patch import source_sha256
from litert_windows_anonymous_mmap_patch import (
    PATCH_PATH as ANONYMOUS_PATCH_PATH,
    SOURCES as ANONYMOUS_SOURCES,
)
from litert_windows_mmap_handle_patch import PATCH_PATH, SOURCE, SOURCES
from source_patch_utils import apply_source_patch

REPO = Path(__file__).resolve().parents[1]
TEST_DIR = REPO / "tests/windows_mmap_handle"
SOURCE_DIR = Path(SOURCE).parent
SWAP_REGRESSION = "REGRESSION move-construction handle count:"
LEAK_REGRESSION = "REGRESSION failed MapViewOfFile handle count:"
INVALID_CLOSE_REGRESSION = "REGRESSION invalid CloseHandle calls:"
MUTATIONS = (
    (
        "swap-omits-file-mapping",
        "  swap(a.file_mapping_, b.file_mapping_);\n",
        "",
        SWAP_REGRESSION,
    ),
    (
        "unmap-early-return-on-null-data",
        "  if (data != nullptr) {",
        "  if (!data) return;\n  if (data != nullptr) {",
        LEAK_REGRESSION,
    ),
    (
        "unmap-drops-close-handle",
        "    CloseHandle(file_mapping);\n",
        "",
        LEAK_REGRESSION,
    ),
    (
        "unmap-closes-null-handle",
        "  if (file_mapping != nullptr && file_mapping != INVALID_HANDLE_VALUE) {\n"
        "    CloseHandle(file_mapping);\n"
        "  }",
        "  CloseHandle(file_mapping);",
        INVALID_CLOSE_REGRESSION,
    ),
)


def require_digest(root: Path, expected: str) -> None:
    actual = source_sha256((root / SOURCE).read_bytes())
    if actual != expected:
        raise RuntimeError(f"{root.name}/{SOURCE} SHA-256: expected {expected}, got {actual}")


def prepare_sources(source_root: Path, scratch: Path) -> tuple[Path, Path]:
    stock, anonymous = ANONYMOUS_SOURCES[SOURCE]
    preimage, postimage = SOURCES[SOURCE]
    require_digest(source_root, stock)
    baseline = scratch / "unpatched-159"
    (baseline / SOURCE_DIR).mkdir(parents=True)
    for stem in ("mmap_handle", "file_util", "windows_util"):
        for extension in ("h", "cc"):
            name = SOURCE_DIR / f"{stem}.{extension}"
            shutil.copyfile(source_root / name, baseline / name)
    # Sparse Windows checkouts can use CRLF, while the patches carry LF context.
    target = baseline / SOURCE
    target.write_bytes(target.read_bytes().replace(b"\r\n", b"\n"))
    apply_source_patch(baseline, REPO / ANONYMOUS_PATCH_PATH)
    require_digest(baseline, anonymous)
    patched = scratch / "patched"
    shutil.copytree(baseline, patched)
    require_digest(patched, preimage)
    apply_source_patch(patched, REPO / PATCH_PATH)
    require_digest(patched, postimage)
    return baseline, patched


def msvc_environment() -> tuple[str, dict[str, str]]:
    program_files = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = Path(program_files) / "Microsoft Visual Studio/Installer/vswhere.exe"
    installation = subprocess.check_output(
        [
            str(vswhere), "-latest", "-products", "*", "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property", "installationPath", "-utf8",
        ],
        encoding="utf-8", timeout=30,
    ).strip()
    if not installation:
        raise RuntimeError("vswhere found no Visual Studio installation with the MSVC x64 toolset")
    vcvars = Path(installation) / "VC/Auxiliary/Build/vcvars64.bat"
    output = subprocess.check_output(
        f'cmd.exe /d /u /s /c "call "{vcvars}" >nul && set"',
        executable=os.environ["ComSpec"], encoding="utf-16-le", timeout=60,
    )
    env = {}
    for line in output.splitlines():
        name, separator, value = line.partition("=")
        if name and separator:
            env[name.upper()] = value
    compiler = shutil.which("cl.exe", path=env["PATH"])
    if not compiler:
        raise RuntimeError("vcvars64.bat did not configure cl.exe")
    return compiler, env


def compile_and_run(
    variant: Path, compiler: str, env: dict[str, str], *expected_regressions: str,
) -> None:
    binary = variant / "mmap_handle_windows_test.exe"
    subprocess.run(
        [
            compiler, "/nologo", "/std:c++17", "/EHsc", "/W3",
            "/D_CRT_SECURE_NO_WARNINGS", "/D_CRT_NONSTDC_NO_WARNINGS",
            "/I", str(TEST_DIR / "shim"), "/I", str(variant),
            str(TEST_DIR / "mmap_handle_windows_test.cc"),
            str(variant / SOURCE_DIR / "file_util.cc"),
            f"/Fe:{binary}",
        ],
        cwd=variant, env=env, check=True, timeout=120,
    )
    attempts = 1 if expected_regressions else 2
    results = []
    for attempt in range(1, attempts + 1):
        result = subprocess.run(
            [str(binary)], cwd=variant, env=env, capture_output=True, text=True, timeout=30,
        )
        print(f"{variant.name} (run {attempt}/{attempts}): exit {result.returncode}", flush=True)
        print(result.stdout + result.stderr, end="", flush=True)
        results.append(result)

    if expected_regressions:
        result = results[0]
        if result.returncode != 1 or not all(
            marker in result.stderr for marker in expected_regressions
        ):
            raise RuntimeError(f"{variant.name}: expected lifecycle regressions {expected_regressions}")
    else:
        exits = [result.returncode for result in results]
        if any(exits):
            raise RuntimeError(
                f"{variant.name}: expected exit 0 in both runs, got {exits}. "
                "The patched control must pass before mutations."
            )


def qualify(source_root: Path, work_dir: Path, mutations: bool) -> None:
    if os.name != "nt":
        raise RuntimeError("Windows MMapHandle qualification requires Windows and MSVC x64")
    compiler, env = msvc_environment()
    work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="wlit159-", dir=work_dir.resolve()) as temp:
        scratch = Path(temp)
        baseline, patched = prepare_sources(source_root, scratch)
        if mutations:
            compile_and_run(
                baseline, compiler, env, SWAP_REGRESSION, LEAK_REGRESSION, INVALID_CLOSE_REGRESSION,
            )
        compile_and_run(patched, compiler, env)
        if mutations:
            original = (patched / SOURCE).read_text(encoding="utf-8")
            for name, before, after, expected_regression in MUTATIONS:
                if original.count(before) != 1:
                    raise RuntimeError(f"{name}: mutation target must occur exactly once")
                variant = scratch / name
                shutil.copytree(patched / SOURCE_DIR, variant / SOURCE_DIR)
                (variant / SOURCE).write_text(
                    original.replace(before, after), encoding="utf-8", newline="\n",
                )
                compile_and_run(variant, compiler, env, expected_regression)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--mutations", action="store_true")
    args = parser.parse_args()
    qualify(args.source_root, args.work_dir, args.mutations)


if __name__ == "__main__":
    main()
