from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_upstream_runtime
from npu_placement_patch import LM_SOURCES as NPU_SOURCES
from stream_finish_reason_patch import SOURCES as FINISH_REASON_SOURCES
from stream_usage_patch import BAZEL_DEFINE, PATCH_PATH, SOURCES, usage_patch_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
PATCH = (REPO_ROOT / PATCH_PATH).read_text(encoding="utf-8")
BRIDGE_BUILD = (REPO_ROOT / "native/bridge/BUILD.bazel").read_text(encoding="utf-8")


def postimage_hunks(path: str) -> list[str]:
    sections = re.split(r"^--- a/(\S+)\n\+\+\+ b/\1\n", PATCH, flags=re.MULTILINE)
    files = dict(zip(sections[1::2], sections[2::2]))
    return [
        " ".join(" ".join(
            line[1:] for line in hunk.splitlines() if line.startswith(("+", " "))
        ).split())
        for hunk in re.split(r"^@@[^\n]*\n", files[path], flags=re.MULTILINE)[1:]
    ]


class StreamUsagePatchTest(unittest.TestCase):
    def test_usage_observation_contract(self) -> None:
        compiler = shutil.which("clang++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "usage"
            subprocess.run([
                compiler, "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=thread", "-g", "-I", str(REPO_ROOT / "native"),
                str(REPO_ROOT / "tests/usage/contract.cc"), "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True)

    def test_patch_touches_exactly_the_pinned_sources(self) -> None:
        targets = re.findall(r"^\+\+\+ b/(\S+)$", PATCH, re.MULTILINE)
        self.assertEqual(sorted(targets), sorted(SOURCES))
        self.assertEqual(re.findall(r"^--- a/(\S+)$", PATCH, re.MULTILINE), targets)

    def test_carries_chain_through_the_shared_sources(self) -> None:
        # Builds apply finish reason, then usage, then (Android) NPU observation.
        for name, (pre, _) in SOURCES.items():
            if name in FINISH_REASON_SOURCES:
                self.assertEqual(pre, FINISH_REASON_SOURCES[name][1], name)
        shared = set(SOURCES) & set(NPU_SOURCES)
        self.assertEqual(shared, {
            "runtime/conversation/BUILD",
            "runtime/conversation/conversation.cc",
            "runtime/framework/resource_management/BUILD",
            "runtime/framework/resource_management/serial_execution_manager.cc",
            "runtime/framework/resource_management/threaded_execution_manager.cc",
        })
        for name in shared:
            self.assertEqual(NPU_SOURCES[name][0], SOURCES[name][1], name)

    def test_decode_counts_accepted_tokens_and_subtracts_the_matched_stop(self) -> None:
        hunks = postimage_hunks("runtime/core/tasks.cc")
        for snippet in (
            # Counted after budget truncation, before the rollback after a stop.
            """stop_token_filter_.ProcessStep(step_tokens));
               auto* usage = litert_lm_native::usage::executing;
               if (usage != nullptr) { usage->Sampled(); }""",
            """if (all_done) {
                 if (usage != nullptr) {
                   usage->Stopped(stop_token_detector_.GetStepsBeforeStopTokens()[0]);
                 }
                 // A multi-token step""",
            """ABSL_RETURN_IF_ERROR(executor.Prefill(inputs, params));
               if (auto* usage = litert_lm_native::usage::executing) {
                 usage->Prefilled(num_token_ids);
               }""",
            """(num_output_candidates != 1 || benchmark_decode_token_count > 0)) {
                 usage->MarkUnavailable();""",
        ):
            with self.subTest(snippet=snippet.split()[0]):
                expected = " ".join(snippet.split())
                self.assertTrue(any(expected in hunk for hunk in hunks), expected)

    def test_each_manager_runs_its_tasks_for_the_scheduling_turn(self) -> None:
        for manager in ("serial", "threaded"):
            hunks = postimage_hunks(
                f"runtime/framework/resource_management/{manager}_execution_manager.cc")
            joined = " ".join(hunks)
            self.assertEqual(joined.count("litert_lm_native::usage::AddingTask usage;"), 2)
            self.assertEqual(joined.count("usage_turn = usage.turn,"), 2)
            for task in ("Tasks::Prefill(", "Tasks::Decode("):
                with self.subTest(manager=manager, task=task):
                    expected = (
                        "litert_lm_native::usage::Scope<litert_lm_native::usage::Turn*> "
                        "usage_scope( litert_lm_native::usage::executing, usage_turn.get()); "
                        f"auto responses = {task}")
                    self.assertTrue(any(expected in hunk for hunk in hunks), expected)

    def test_conversation_finalizes_before_the_final_callback_and_skips_refills(self) -> None:
        added = [line[1:] for line in PATCH.split(
            "+++ b/runtime/conversation/conversation.cc\n", 1)[1].split("\ndiff --git", 1)[0]
            .splitlines() if line.startswith("+")]
        scheduling = [line for line in added if "usage::scheduling" in line
                      or "usage::Schedule(" in line]
        # The user prefill and its decode; never the KV-cache refill.
        self.assertEqual(len(scheduling), 2)
        hunks = postimage_hunks("runtime/conversation/conversation.cc")
        expected = " ".join("""
            if (!message.ok() || IsEndOfTurnMessage(*message)) {
              // An error can leave a prefill or decode step partly counted.
              SetLastNativeUsage(message.ok() || absl::IsCancelled(message.status())
                                     ? usage_turn->Finalize()
                                     : litert_lm_native::usage::Unavailable());
            }
            cb(std::move(message));
        """.split())
        self.assertTrue(any(expected in hunk for hunk in hunks))

    def test_c_api_resets_before_parsing_and_reports_on_final_chunks(self) -> None:
        hunks = " ".join(postimage_hunks("c/conversation.cc"))
        self.assertEqual(hunks.count(
            "conversation->conversation->SetLastNativeUsage( "
            "litert_lm_native::usage::Unavailable()); LITERT_LM_C_RETURN_IF_NULL(message_json);"), 2)
        self.assertEqual(hunks.count(
            "const LiteRtLmNativeUsage usage = conversation->GetLastNativeUsage();"), 2)

    def test_bazel_define_selects_the_bridge_usage_api(self) -> None:
        key, value = BAZEL_DEFINE.removeprefix("--define=").split("=")
        self.assertIn(f'define_values = {{"{key}": "{value}"}}', BRIDGE_BUILD)
        self.assertIn('":usage_api": ["LITERT_LM_USAGE_API=1"]', BRIDGE_BUILD)
        self.assertIn('hdrs = ["usage_observation.h", "usage_values.h"]', BRIDGE_BUILD)

    def test_build_applies_usage_after_finish_reason_and_before_npu(self) -> None:
        for platform, arch in (("macos", "arm64"), ("android", "arm64")):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                order = []
                with patch.object(build_upstream_runtime, "materialize_git_lfs_libraries", return_value=0), \
                     patch.object(build_upstream_runtime, "verify_carried_dependency_pins"), \
                     patch.object(build_upstream_runtime, "fetch_audited_archives"), \
                     patch.object(build_upstream_runtime, "patch_huggingface_token_bytes"), \
                     patch.object(build_upstream_runtime, "apply_android_gpu_safety"), \
                     patch.object(build_upstream_runtime, "apply_gpu_resource_status"), \
                     patch.object(build_upstream_runtime, "patch_android_automatic_gpu"), \
                     patch.object(build_upstream_runtime, "patch_upstream_workspace"), \
                     patch.object(build_upstream_runtime, "source_carries_prepared", return_value=False), \
                     patch.object(build_upstream_runtime, "patch_asr_untimed_overlap"), \
                     patch.object(build_upstream_runtime, "patch_stream_finish_reason",
                                  side_effect=lambda *_: order.append("finish")), \
                     patch.object(build_upstream_runtime, "patch_stream_usage",
                                  side_effect=lambda *_: order.append("usage")) as apply, \
                     patch.object(build_upstream_runtime, "apply_npu_placement",
                                  side_effect=lambda *_: order.append("npu")), \
                     patch.object(build_upstream_runtime, "apply_npu_resolved_settings",
                                  side_effect=lambda *_: order.append("npu settings")), \
                     patch.object(build_upstream_runtime, "bazel_command", return_value=["bazel"]), \
                     patch.object(build_upstream_runtime, "run", side_effect=RuntimeError("captured build")) as run:
                    with self.assertRaisesRegex(RuntimeError, "captured build"):
                        build_upstream_runtime.build_runtime(root, platform, arch, "v0.21.0", "3")
                apply.assert_called_once_with(root, "v0.21.0")
                self.assertEqual(order, ["finish", "usage", "npu", "npu settings"][
                    :4 if platform == "android" else 2])
                self.assertIn(BAZEL_DEFINE, run.call_args.args[0])

    def test_patch_fails_closed_on_unaudited_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in SOURCES:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("// not the audited v0.21.0 source\n")
            with self.assertRaisesRegex(RuntimeError, "requalify the stream usage patch"):
                build_upstream_runtime.patch_stream_usage(root, "v0.21.0")
            build_upstream_runtime.patch_stream_usage(root, "v0.20.2")

    def test_manifest_records_every_patched_source(self) -> None:
        records = usage_patch_manifest("v0.21.0")
        self.assertEqual({r["source"]: (r["preimageSha256Lf"], r["postimageSha256Lf"])
                          for r in records}, SOURCES)
        self.assertEqual({r["id"] for r in records}, {"stream-usage"})
        self.assertEqual(usage_patch_manifest("v0.20.2"), [])


if __name__ == "__main__":
    unittest.main()
