"""Keep Android GPU backend selection automatic in the source-built runtime."""

import hashlib
import json
from pathlib import Path

from source_patch_utils import active_source_carries, apply_source_patch

PATCH_PATH = "native/bridge/android_automatic_gpu_v020.patch"
SOURCES = {
    "runtime/executor/BUILD": (
        "2820421d945e95b77df59006e0addb982756fb360ad04ba2409218d78ccaf862",
        "d7cf554879e31e5952a923aa28762c164be4998149b21b8027b59b6d619667dd",
    ),
    "runtime/components/BUILD": (
        "9a451f204750e23aca69c8055f498cb7ed8b5653801aca69a8a7203b874db94b",
        "51de2304edcfba97749de4ff2cc86666b5bd76dec2c17a78335728247d9caf30",
    ),
}
EXECUTOR_PREFIX = "//runtime/executor:"
EXECUTORS = (
    "audio_litert_compiled_model_executor",
    "litert_compiled_model_executor_utils",
    "llm_executor_settings_utils",
    "vision_litert_compiled_model_executor",
)
FORCED_BACKEND = "LITERT_USE_WEBGPU_ACCELERATOR"


def _digest(source: Path) -> str:
    return hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def apply(source_root: Path, tag: str) -> None:
    if not active_source_carries(tag):
        return
    observed = {name: _digest(source_root / name) for name in SOURCES}
    if all(observed[name] == after for name, (_, after) in SOURCES.items()):
        return
    if any(observed[name] != before for name, (before, _) in SOURCES.items()):
        raise RuntimeError("Android GPU BUILD sources changed; requalify automatic backend patch")
    apply_source_patch(source_root, Path(__file__).resolve().parents[1] / PATCH_PATH)
    if any(_digest(source_root / name) != after for name, (_, after) in SOURCES.items()):
        raise RuntimeError("Android GPU BUILD postimage mismatch; requalify automatic backend patch")


def manifest(tag: str) -> list[dict]:
    if not active_source_carries(tag):
        return []
    digest = hashlib.sha256((Path(__file__).resolve().parents[1] / PATCH_PATH).read_bytes()).hexdigest()
    return [{
        "id": "android-automatic-gpu",
        "path": PATCH_PATH,
        "sha256": digest,
        "source": name,
        "preimageSha256Lf": before,
        "postimageSha256Lf": after,
        "scope": "Android source-built runtimes only; combined accelerator and both static samplers",
    } for name, (before, after) in SOURCES.items()]


def executor_compile_query(runtime_target: str) -> str:
    labels = "|".join(EXECUTORS)
    return f'mnemonic("CppCompile", filter("^{EXECUTOR_PREFIX}({labels})$", deps({runtime_target})))'


def verify_executor_compile_actions(output: str) -> None:
    graph = json.loads(output)
    targets = {target["id"]: target["label"] for target in graph.get("targets", [])}
    checked = set()
    for action in graph.get("actions", []):
        label = targets[action["targetId"]]
        arguments = action["arguments"] + [
            arg for params in action.get("paramFiles", []) for arg in params["arguments"]
        ]
        if any(arg.split("=", 1)[0] in {FORCED_BACKEND, f"-D{FORCED_BACKEND}"} for arg in arguments):
            raise RuntimeError(f"Android GPU backend is forced to WebGPU in {label}")
        checked.add(label)
    missing = {EXECUTOR_PREFIX + executor for executor in EXECUTORS} - checked
    if missing:
        raise RuntimeError(f"Android GPU compile actions missing for {', '.join(sorted(missing))}")
    print("Verified Android GPU backend is automatic in: " + ", ".join(sorted(checked)), flush=True)
