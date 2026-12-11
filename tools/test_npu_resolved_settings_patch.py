import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from asr_overlap_patch import source_patch_manifest
from litert_lm_symbols import NPU_RESOLVED_SETTINGS_SYMBOLS, required_bridge_symbols
from npu_placement_patch import LM_SOURCES as NPU_SOURCES
from npu_resolved_settings_patch import PATCH_PATH, SOURCES, manifest

ROOT = Path(__file__).resolve().parents[1]
PATCH = (ROOT / PATCH_PATH).read_text(encoding="utf-8")
EXECUTOR = "runtime/executor/llm_litert_npu_compiled_model_executor.cc"
FACTORY = "runtime/executor/llm_litert_compiled_model_executor_factory.cc"


def postimage(patch: str, path: str) -> str:
    """The patched lines of one file, hunks joined in order."""
    sections = re.split(r"^--- a/(\S+)\n\+\+\+ b/\1\n", patch, flags=re.MULTILINE)
    body = dict(zip(sections[1::2], sections[2::2]))[path].split("\ndiff --git", 1)[0]
    return "\n".join(line[1:] for line in body.splitlines()
                     if line.startswith(("+", " ")) and not line.startswith("+++"))


def segment(text: str, start: str, end: str, *, include_end: bool) -> str:
    begin = text.index(start)
    stop = text.index(end, begin) + (len(end) if include_end else 0)
    return text[begin:stop] + "\n"


def run_contract(patch: str, *, android: bool = True) -> subprocess.CompletedProcess:
    compiler = shutil.which("clang++") or shutil.which("g++")
    executor = postimage(patch, EXECUTOR)
    factory = postimage(patch, FACTORY)
    with tempfile.TemporaryDirectory() as directory:
        generated = Path(directory)
        (generated / "settings_resolution.inc").write_text(segment(
            executor, "  LlmExecutorSettings mutable_settings = executor_settings;",
            "  const proto::LlmMetadata* llm_metadata", include_end=False))
        (generated / "method_selection.inc").write_text(segment(
            executor, "  MaskUpdateMethod mask_update_method = MaskUpdateMethod::kModel;",
            "  // We create the auxiliary components", include_end=False))
        (generated / "generic_plugin_path.inc").write_text("\n".join(
            line for line in factory.splitlines() if "ResolvedSettingsRecorder" in line) + "\n")
        binary = generated / "resolved_settings"
        fixture = ROOT / "tests/npu_placement"
        subprocess.run([
            compiler, "-std=c++17", "-pthread", "-Wall", "-Werror",
            *(["-D__ANDROID__"] if android else []),
            "-I", str(ROOT / "native"), "-I", str(fixture / "shim"), "-I", str(generated),
            str(ROOT / "native/bridge/npu_placement.cc"),
            str(fixture / "resolved_settings_contract.cc"), "-o", str(binary),
        ], check=True, timeout=120)
        return subprocess.run([str(binary)], capture_output=True, timeout=30)


class NpuResolvedSettingsPatchTest(unittest.TestCase):
    def setUp(self) -> None:
        if not (shutil.which("clang++") or shutil.which("g++")):
            self.skipTest("C++ compiler unavailable")

    def test_patched_resolution_reports_metadata_overrides_and_ringbuffer(self) -> None:
        result = run_contract(PATCH)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_other_platforms_report_nothing(self) -> None:
        result = run_contract(PATCH, android=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_contract_kills_resolution_mutations(self) -> None:
        mutations = {
            "ignores the ringbuffer": (
                "+      context_groups[0].layout.uses_ringbuffer,\n",
                "+      false,\n"),
            "reports the requested cache update instead of the selected one": (
                "+      cache_update_method == KVCacheUpdateMethod::kWH);\n",
                "+      npu_config_status->use_hw_cache_update_for_npu.value_or(false));\n"),
            "records options after metadata resolution as explicit": (
                "+  litert_lm_native::npu::ResolvedSettingsRecorder resolved_settings;\n"
                "+  if (auto configured = mutable_settings.GetBackendConfig<NpuConfig>();\n"
                "+      configured.ok()) {\n"
                "+    resolved_settings.Configured(\n"
                "+        litert_lm_native::npu::ConfiguredOptions(*configured));\n"
                "+  }\n",
                "+  litert_lm_native::npu::ResolvedSettingsRecorder resolved_settings;\n"),
            "omits the missing-metadata warning": (
                "+    ABSL_LOG(WARNING)\n"
                "+        << \"The model has no LlmNpuExecutorMetadata.",
                "+    ABSL_LOG(INFO)\n"
                "+        << \"The model has no LlmNpuExecutorMetadata."),
            "skips the generic path": (
                "+    litert_lm_native::npu::ResolvedSettingsRecorder().GenericPluginPath();\n",
                "+    (void)0;  // ResolvedSettingsRecorder\n"),
        }
        for name, (old, new) in mutations.items():
            with self.subTest(name):
                self.assertEqual(PATCH.count(old), 1, old)
                self.assertNotEqual(run_contract(PATCH.replace(old, new)).returncode, 0)

    def test_contract_kills_bridge_mutations(self) -> None:
        source = ROOT / "native/bridge/npu_placement.cc"
        original = source.read_text(encoding="utf-8")
        mutations = {
            "accepts any struct size": (
                "if (!out_settings || out_settings->struct_size != sizeof(*out_settings)) {",
                "if (!out_settings) {"),
            "drops resolution after a failed create": (
                "  *out_settings = observation.resolved_settings;\n",
                "  if (status == kLiteRtLmStatusOk)\n"
                "    *out_settings = observation.resolved_settings;\n"),
        }
        try:
            for name, (old, new) in mutations.items():
                with self.subTest(name):
                    self.assertEqual(original.count(old), 1, old)
                    source.write_text(original.replace(old, new), encoding="utf-8")
                    self.assertNotEqual(run_contract(PATCH).returncode, 0)
        finally:
            source.write_text(original, encoding="utf-8")


class NpuResolvedSettingsCarryTest(unittest.TestCase):
    def test_patch_touches_exactly_the_pinned_sources(self) -> None:
        targets = re.findall(r"^\+\+\+ b/(\S+)$", PATCH, re.MULTILINE)
        self.assertEqual(sorted(targets), sorted(SOURCES))
        self.assertEqual(re.findall(r"^--- a/(\S+)$", PATCH, re.MULTILINE), targets)

    def test_preimages_chain_onto_the_npu_observation_postimages(self) -> None:
        shared = set(SOURCES) & set(NPU_SOURCES)
        self.assertEqual(shared, {"runtime/executor/BUILD", EXECUTOR})
        for name in shared:
            self.assertEqual(SOURCES[name][0], NPU_SOURCES[name][1], name)

    def test_generic_path_is_recorded_only_without_tf_lite_aux(self) -> None:
        factory = postimage(PATCH, FACTORY)
        branch = segment(factory, "if (!aux_model_buffer.ok() || aux_model_buffer->empty()) {",
                         "return CreateCpuOrGpuLlmLiteRtCompiledModelExecutor(",
                         include_end=False)
        self.assertIn("ResolvedSettingsRecorder().GenericPluginPath();", branch)
        self.assertEqual(factory.count("ResolvedSettingsRecorder"), 1)
        self.assertIn('#include "bridge/npu_observation.h"', factory)
        build = postimage(PATCH, "runtime/executor/BUILD")
        target = segment(build, 'name = "llm_litert_compiled_model_executor_factory"',
                         '"//runtime/components:model_resources"', include_end=False)
        self.assertIn('"//bridge:npu_observation"', target)

    def test_manifest_follows_npu_observation(self) -> None:
        records = manifest("v0.20.2")
        self.assertEqual([r["source"] for r in records], list(SOURCES))
        ids = [r["id"] for r in source_patch_manifest("v0.20.2")]
        first = ids.index("npu-resolved-settings")
        self.assertEqual(ids[first - 1], "npu-placement-observation")
        self.assertEqual(ids.count("npu-resolved-settings"), len(SOURCES))
        self.assertEqual(manifest("v0.20.0"), [])

    def test_exports_are_required(self) -> None:
        header = (ROOT / "native/bridge/npu_placement.h").read_text(encoding="utf-8")
        for symbol in NPU_RESOLVED_SETTINGS_SYMBOLS:
            self.assertIn(symbol.decode() + "(", header)
            self.assertIn(symbol, required_bridge_symbols("v0.20.2"))
        self.assertTrue(set(NPU_RESOLVED_SETTINGS_SYMBOLS).isdisjoint(
            required_bridge_symbols("v0.19.1")))


if __name__ == "__main__":
    unittest.main()
