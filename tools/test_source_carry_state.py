import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import build_upstream_runtime
import source_carry_state
from asr_overlap_patch import source_patch_manifest
from source_carry_state import expected_source_digests, source_carries_prepared, source_carry_order

TAG = "v0.21.0"
PLATFORMS = ("android", "ios", "linux", "macos", "windows")
ANDROID_ONLY = {
    "runtime/components/BUILD",
    "runtime/executor/BUILD",
    "runtime/executor/llm_litert_compiled_model_executor.cc",
    "runtime/executor/llm_litert_compiled_model_executor_factory.cc",
    "runtime/executor/llm_litert_npu_compiled_model_executor.cc",
}
APPLIERS = {
    "android-automatic-gpu": "patch_android_automatic_gpu",
    "asr-untimed-overlap": "patch_asr_untimed_overlap",
    "stream-finish-reason": "patch_stream_finish_reason",
    "stream-usage": "patch_stream_usage",
    "npu-placement-observation": "apply_npu_placement",
    "npu-resolved-settings": "apply_npu_resolved_settings",
    "huggingface-token-bytes": "patch_huggingface_token_bytes",
    "android-qwen3-gpu-safety": "apply_android_gpu_safety",
    "litert-gpu-buffer-limit-status": "apply_gpu_resource_status",
}


def write_digest_tree(root: Path, digests: dict[str, str]) -> None:
    for name, digest in digests.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(digest, encoding="utf-8")


class SourceCarryStateTest(unittest.TestCase):
    def setUp(self) -> None:
        # Fixture files contain the digest they stand for.
        digest = patch.object(source_carry_state, "source_sha256", bytes.decode)
        digest.start()
        self.addCleanup(digest.stop)

    def state(self, digests: dict[str, str], platform: str, *, required: bool = False) -> bool:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_digest_tree(root, digests)
            return source_carries_prepared(root, platform, TAG, required=required)

    def test_order_covers_every_in_tree_carry_in_the_inventory(self) -> None:
        inventory_ids = {
            entry["id"] for entry in source_patch_manifest(TAG) if "@" not in entry["source"]
        }
        self.assertEqual(
            {carry for platform in PLATFORMS for carry in source_carry_order(platform)},
            inventory_ids,
        )
        self.assertEqual(
            source_carry_order("windows")[-2:],
            ("android-qwen3-gpu-safety", "litert-gpu-buffer-limit-status"),
        )

    def test_untouched_paths_stay_stock(self) -> None:
        for platform in PLATFORMS:
            with self.subTest(platform=platform):
                stock, prepared = expected_source_digests(platform, TAG)
                self.assertEqual(len(stock), 27)
                untouched = {path for path in stock if prepared[path] == stock[path]}
                self.assertEqual(untouched, set() if platform == "android" else ANDROID_ONLY)

    def test_prepared_and_stock_trees(self) -> None:
        for platform in PLATFORMS:
            with self.subTest(platform=platform):
                stock, prepared = expected_source_digests(platform, TAG)
                self.assertTrue(self.state(prepared, platform))
                self.assertTrue(self.state(prepared, platform, required=True))
                self.assertFalse(self.state(stock, platform))
                with self.assertRaisesRegex(RuntimeError, "requalify"):
                    self.state(stock, platform, required=True)

    def test_partial_trees_need_a_fresh_source_root(self) -> None:
        for platform in PLATFORMS:
            stock, prepared = expected_source_digests(platform, TAG)
            order = source_carry_order(platform)
            for count in range(1, len(order)):
                with self.subTest(platform=platform, carries=count):
                    with patch.object(source_carry_state, "source_carry_order", return_value=order[:count]):
                        _, partial = expected_source_digests(platform, TAG)
                    with self.assertRaisesRegex(RuntimeError, "fresh --source-root"):
                        self.state(partial, platform)
            for path, stock_digest in stock.items():
                for digest in (stock_digest, "0" * 64, None):
                    if digest == prepared[path]:
                        continue
                    with self.subTest(platform=platform, path=path, digest=digest):
                        partial = prepared.copy()
                        if digest is None:
                            del partial[path]
                        else:
                            partial[path] = digest
                        with self.assertRaisesRegex(RuntimeError, "fresh --source-root"):
                            self.state(partial, platform)

    def test_another_platforms_tree_needs_a_fresh_source_root(self) -> None:
        prepared = {platform: expected_source_digests(platform, TAG)[1] for platform in PLATFORMS}
        common = {"ios", "linux", "macos", "windows"}
        for have in PLATFORMS:
            for want in PLATFORMS:
                with self.subTest(have=have, want=want):
                    if have == want or {have, want} <= common:
                        self.assertTrue(self.state(prepared[have], want))
                    else:
                        with self.assertRaisesRegex(RuntimeError, f"not {want}.*fresh --source-root"):
                            self.state(prepared[have], want)
        for platform in PLATFORMS[1:]:
            for path in ANDROID_ONLY:
                with self.subTest(platform=platform, path=path):
                    tree = prepared[platform] | {path: prepared["android"][path]}
                    with self.assertRaisesRegex(RuntimeError, "fresh --source-root"):
                        self.state(tree, platform)

    def test_unrecognized_stock_sources_are_left_to_the_carries(self) -> None:
        for platform in PLATFORMS:
            stock, _ = expected_source_digests(platform, TAG)
            for path in stock:
                with self.subTest(platform=platform, path=path):
                    self.assertFalse(self.state(stock | {path: "0" * 64}, platform))

    def test_inventory_must_chain_in_the_declared_order(self) -> None:
        order = source_carry_order("android")
        swapped = list(order)
        finish = swapped.index("stream-finish-reason")
        usage = swapped.index("stream-usage")
        swapped[finish], swapped[usage] = swapped[usage], swapped[finish]
        for invalid_order, message in (
            (tuple(swapped), "does not follow the inventory"),
            ((*order, "unlisted"), "missing from the inventory"),
        ):
            with (
                self.subTest(message=message),
                patch.object(source_carry_state, "source_carry_order", return_value=invalid_order),
                self.assertRaisesRegex(RuntimeError, message),
            ):
                expected_source_digests("android", TAG)

    def test_build_applies_the_declared_order(self) -> None:
        for platform in PLATFORMS:
            with self.subTest(platform=platform), ExitStack() as mocks:
                applied = []
                for carry, name in APPLIERS.items():
                    mocks.enter_context(patch.object(
                        build_upstream_runtime, name,
                        side_effect=lambda *_, carry=carry: applied.append(carry),
                    ))
                build_upstream_runtime.apply_source_carries(Path("unused"), platform, TAG)
                self.assertEqual(tuple(applied), source_carry_order(platform))


if __name__ == "__main__":
    unittest.main()
