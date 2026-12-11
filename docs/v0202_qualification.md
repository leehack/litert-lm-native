# LiteRT-LM v0.20.2 qualification

The source-build baseline is [LiteRT-LM v0.20.2](https://github.com/google-ai-edge/LiteRT-LM/releases/tag/v0.20.2)
at `5a1cfa11ddc9c46c81a9641224ab4204c1ae8f83`. The C API headers are unchanged
and declare version `1.1.0`. The C API 1.2 review tracked in
[#140](https://github.com/leehack/litert-lm-native/issues/140) remains open.

[Upstream #5006](https://github.com/google-ai-edge/LiteRT-LM/pull/5006) merges
four changes since `e88157cd`: the Metal buffer-limit fix, Git diff headers
for Bazel's repository patcher, a GPU vendor check compatible with the pinned
ML Drift revision, and the MSVC file-descriptor fix.

| Build dependency | Unchanged pin |
| --- | --- |
| LiteRT 2.4.1 | `28e1e805d5abc7ecd1951f8cf0fbde739cd6f709` |
| TensorFlow | `5c0b7a5946f0f485e3a532b2a00e03f42a6e14c1` |
| ML Drift | `1b18771f44c0be3d972847b31a80f6dc3d6964b5` |
| XNNPACK | `d89ef6669a14db203b3b7935b1b3862cb63fb6df` |

The Windows C API now creates the platform-specific file descriptor outside the
macro argument. The corresponding owner carry is retired, and the Android
Qwen3 GPU preflight is checked against the updated `c/engine.cc` preimage and
postimage. Windows, macOS, iOS and Linux can reuse the same prepared source tree.

Windows, macOS and iOS verify the ML Drift archive digest, Bazel output-tree
hash, `metal_buffer_limits.patch` and its source postimages. The upstream patch
limits native Metal buffer slots to 0–30 and also changes argument budgeting
for other ML Drift backends.

## Release provenance

The stable `v0.20.2` candidate declares `officialUpstreamAssets: false`.
Upstream published CLI assets for this tag. The native release uses eight
source-built runtime bundles, five Apple XCFramework archives, a combined
prebuilts archive, and three metadata files for 17 release assets. The manifest
has 56 carry records across 14 active carry IDs.

The frozen fixtures capture only the terminal inventories from `v0.20.0-2`
(44 records) and `v0.20.1-5` (57 records, including `windows-engine-fd`).
Use each earlier release's recorded native commit to validate its carry
provenance. See the [release protocol](release_protocol.md).

## Hardware evidence

All runs used an Apple M4 Max on macOS 27.2.1 and Gemma 4 E2B
(`181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c`) unless
noted. The chat check asks for `2+2` greedily.

[Upstream #4886](https://github.com/google-ai-edge/LiteRT-LM/issues/4886)
reports the buffer-limit error on a source build with the native Metal delegate
selected. Both revisions were built from unmodified upstream sources with
Bazel 7.6.1, `//c:litert-lm`, `--config=macos_arm64 -c opt` and
`--//runtime/executor:gpu_accelerator=metal`.

| Native Metal source build | Library SHA-256 | GPU result |
| --- | --- | --- |
| `e88157cd` (v0.20.1) | `29c5e8b2c5aa486d9385d86eb3e9a0a0e09338d3b651c2b0d793115635fa7103` | Engine creation fails in both runs: Metal rejects `[[buffer(31)]]` and `[[buffer(32)]]` |
| `5a1cfa11` (v0.20.2) | `6c09a4bcfebf207d766ced49747b8c64fba3a7d11a6c8c79dd3e57bf9f4cf4b1` | Returns `4` and exits cleanly |

The v0.20.2 build also returned `4` on CPU, and its materialized ML Drift
sources match the pinned postimages.

The packaged runtimes use the default WebGPU delegate on the Metal adapter,
so they check compatibility and do not exercise the native Metal error. The
published `v0.20.1-5` dylib
(`01c145cd6398434f3302a7ebfd3c288dec3d9f148e3535cd6702aefe011222ca`) and the
upstream v0.20.2 `litert_lm_main` CLI returned `4`.

The v0.20.2 runtime was built on the same host with
`build_upstream_runtime.py` at native commit `b7d228c2`
(`37c8a8554365e0bff03dcff72cb0298d2c263f075b744a0253b7566005ccc5df`). It is not
the CI or release artifact.

| Check | Backends | Result |
| --- | --- | --- |
| Chat | GPU, CPU | `4`, clean exit; `v0.20.1-5` gives the same answer |
| `litert_lm_usage_smoke.py` | GPU, CPU | Passes, with several turns on one engine |
| `litert_lm_spatial_staging_smoke.py`, Qwen3-0.6B (`c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108`), 8 CPU load workers | GPU | 200/200 arithmetic and 200/200 Montréal outputs exact, no Dawn validation errors |

The Windows D3D12 control has not run. Android S24 OpenCL and Tensor G6 checks
are deferred to the release candidate or consumer repin. MedGemma 2 E4B weights
require HAI-DEF access and are deferred to
[#141](https://github.com/leehack/litert-lm-native/issues/141).

## Workaround inventory

This is the [#19](https://github.com/leehack/litert-lm-native/issues/19)
inventory for v0.20.2. The 14 active source carry IDs are recorded in
`upstream.sourcePatches`. The Dawn rollback and ASR bridge have their own
manifest fields.

| Workaround | Manifest record | Upstream state | Retire when |
| --- | --- | --- | --- |
| ASR C ABI bridge | `abi.asrBridge` | No upstream ASR C API ([LiteRT-LM#3058](https://github.com/google-ai-edge/LiteRT-LM/issues/3058)) | A tagged upstream ASR C ABI offers push PCM, backpressure, reset and cancel, and llamadart migrates. `has_asr_bridge` requires requalification after v0.20.2. |
| Untimed ASR overlap alignment | `asr-untimed-overlap` | [Unposted draft](asr_untimed_overlap_upstream_issue.md) | A tagged equivalent passes the model-free negative suite and packaged real-model proof. |
| Stream finish reasons ([#78](https://github.com/leehack/litert-lm-native/issues/78)) | `stream-finish-reason` | C API 1.2 on upstream `main` reports `stop` for both a stop token and the output budget | Upstream distinguishes stop token, output budget and full context. |
| Per-turn token usage ([#91](https://github.com/leehack/litert-lm-native/issues/91)) | `stream-usage` | C API 1.2 on upstream `main` adds executor statistics, not exact per-turn counts | Upstream reports per-turn prompt and completion counts without stop tokens, including cancelled turns. |
| Android NPU placement and turn progress ([#137](https://github.com/leehack/litert-lm-native/issues/137)) | `npu-placement-observation` | No upstream equivalent | Upstream reports primary-graph admission and completed NPU dispatch. |
| Resolved NPU settings ([#136](https://github.com/leehack/litert-lm-native/issues/136)) | `npu-resolved-settings` | No C API reports resolved NPU options; the resolution log needs debug logging the C API cannot enable ([LiteRT-LM#4826](https://github.com/google-ai-edge/LiteRT-LM/issues/4826) open) | A tagged upstream reports the resolved NPU executor options and warns when `LlmNpuExecutorMetadata` is absent. |
| Android OpenCL device record ([#148](https://github.com/leehack/litert-lm-native/issues/148)) | `litert-opencl-device-record` | No runtime log names the OpenCL device LiteRT creates; WebGPU logs `Selected adapter:` | A tagged LiteRT logs the created OpenCL device name, vendor and type at info level, and llamadart no longer reads the record. |
| Android Qwen3 GPU preflight | `android-qwen3-gpu-safety` | The C API enters the engine factory without refusing affected devices | Upstream fails safely on affected Android GPUs. |
| Android automatic GPU backend | `android-automatic-gpu` | Upstream BUILD forces the WebGPU define in executors | Upstream links OpenCL and WebGPU accelerators and samplers together. |
| Android Dawn rollback | `prebuiltOverrides` | [LiteRT-LM#2202](https://github.com/google-ai-edge/LiteRT-LM/issues/2202) open; the Pixel 9 Pro `VK_ERROR_DEVICE_LOST` repro is unfiled | Repeated Gemma 4 and Qwen GPU runs pass on Pixel 9 Pro (Mali-G715) without the rollback. |
| Hugging Face grammar token bytes ([#100](https://github.com/leehack/litert-lm-native/issues/100)) | `huggingface-token-bytes` | No upstream ByteLevel inversion or whitespace bound | A tagged release exposes ByteLevel bytes with whitespace and depth guards, and the Qwen3 schema qualifier passes. |
| XNNPACK PF32 SME2 rollback ([#82](https://github.com/leehack/litert-lm-native/issues/82)) | `xnnpack-pf32-sme2` | [XNNPACK#11789](https://github.com/google/XNNPACK/issues/11789) open; v0.20.2 pins XNNPACK `d89ef666` | A tagged release pins a fixed XNNPACK and M4 Max multithreaded f32 runs are deterministic. |
| XNNPACK PQS8/QC4W SME2 opt-out ([#84](https://github.com/leehack/litert-lm-native/issues/84)) | `xnnpack-pqs8-qc4w-sme2` | [XNNPACK#11793](https://github.com/google/XNNPACK/issues/11793) open | A tagged release pins an XNNPACK with a single-row SME2 kernel and SME2 decode speed matches. |
| Linux XNNPACK fresh cache ([#116](https://github.com/leehack/litert-lm-native/issues/116)) | `litert-xnnpack-fresh-cache` | See the [Linux cache-delete stall record](v0201_qualification.md#linux-xnnpack-cache-delete-stall) | A tagged LiteRT avoids the zero-length truncate on fresh caches or publishes caches atomically, and a cold Linux ext4 delete takes under 500 ms. |
| Windows ML Drift anonymous file mapping ([#154](https://github.com/leehack/litert-lm-native/issues/154)) | `litert-windows-anonymous-mmap` | [LiteRT#12852](https://github.com/google-ai-edge/LiteRT/issues/12852) open | A tagged LiteRT passes `nullptr` to `CreateFileMappingA` in `MMapHandle::Map`. |
| Windows ML Drift MMapHandle swap and leak ([#159](https://github.com/leehack/litert-lm-native/issues/159)) | `litert-windows-mmap-handle` | Tracked in the owner repository | A tagged LiteRT swaps `file_mapping_` with the view, closes it when the view is null, and passes the Windows MMapHandle qualifier. |
