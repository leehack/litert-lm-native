# LiteRT-LM v0.20.1 qualification

PR builds target [LiteRT-LM v0.20.1](https://github.com/google-ai-edge/LiteRT-LM/releases/tag/v0.20.1)
at `e88157cd09316fbc8d55956c9e46a05c61c31f42`. The native stable release
identity is `v0.20.1`. The C API version is `1.1.0`.

On 2026-12-07 upstream moved `v0.20.1` from
`12e5b6543934ee7a8707dbf8b8093dd232ce52d9` to
`e88157cd09316fbc8d55956c9e46a05c61c31f42`.
[Upstream #4979](https://github.com/google-ai-edge/LiteRT-LM/pull/4979) changes
three files. `.github/workflows/ml-ci-build.yml` and
`.github/workflows/ml-ci-build-android.yml` install `gh`. `WORKSPACE` updates
`@ml_drift` repository commands to use portable `sed -i.bak`, add a flatc
include path, omit `-ldl` on Windows, and cast the four Vulkan version sentinels.
LiteRT-LM runtime C/C++ and dependency pins are unchanged. The Vulkan header
matches the retired owner's patched bytes, and the official Apple archive
digests are unchanged. Earlier physical-device and M4 Max spatial-staging
evidence belongs to `12e5b654`. The moved commit requires fresh PR qualification.

| Build dependency | Exact pin |
| --- | --- |
| LiteRT 2.4.1 | `28e1e805d5abc7ecd1951f8cf0fbde739cd6f709` |
| TensorFlow | `5c0b7a5946f0f485e3a532b2a00e03f42a6e14c1` |
| ML Drift | `1b18771f44c0be3d972847b31a80f6dc3d6964b5` |
| XNNPACK, selected through TensorFlow's vendored XLA | `d89ef6669a14db203b3b7935b1b3862cb63fb6df` |

The LiteRT archive applies the upstream fused SDPA shader patch before the
owner patches. The builder normalizes the upstream patch's file headers so the
entire list uses `-p1`. It checks archive identities, Bazel tree hashes, and
the patched shader and carry postimages.

## Carry decisions

| Carry | v0.20.1 decision |
| --- | --- |
| Stream finish reasons | Keep. Refresh digests for the upstream conversation implementation and header. |
| Stream token usage | Add ([#91](https://github.com/leehack/litert-lm-native/issues/91)). Applies after the finish-reason patch. Of its sources, only the conversation implementation and header differ between v0.20.0 and v0.20.1, in rewinding configuration outside the patched code. |
| Resolved NPU settings | Add ([#136](https://github.com/leehack/litert-lm-native/issues/136)). Applies after NPU observation on Android; its executor BUILD and NPU executor preimages are the observation postimages. Upstream defaults are unchanged. |
| NPU placement and turn progress | Keep. Rebase the observation dependency for the reworked NPU executor. Keep the LiteRT observation hooks on the new runtime source. Refresh the conversation and execution-manager context and digests onto the usage postimages. |
| Android automatic GPU and Qwen3 preflight | Keep. The executor BUILD file receives the automatic-GPU patch before the NPU placement patch. |
| Android Dawn | Keep both checksum-pinned rollback libraries pending Pixel Mali qualification. Validate the linked runtime's imports against the packaged libraries' exports. |
| ASR overlap, Hugging Face grammar, Windows C API file descriptor | Keep the previous source patches. |
| Source-root reuse | Apply in-tree carries to stock sources in the order declared in [`tools/source_carry_state.py`](../tools/source_carry_state.py). Android applies automatic GPU, ASR overlap, finish reasons, usage, NPU observation, resolved NPU settings, Hugging Face token bytes, and Qwen3 GPU preflight. iOS, Linux, and macOS apply ASR overlap, finish reasons, usage, Hugging Face token bytes, and Qwen3 GPU preflight. Windows applies those five followed by the file-descriptor carry. Reuse a tree at the requested platform's postimages and refuse partial or incompatible trees. |
| Linux XNNPACK fresh cache | Keep and repin the LiteRT cache files. |
| XNNPACK PF32 and PQS8/QC4W | Keep in order. The new XNNPACK commit changes `gemm-config.c` digests. The three PF32 kernel files retain their digests. |
| Windows TensorFlow Android rules | Use TensorFlow's `build_bazel_rules_android` v0.1.1 declaration. It has no repository shell edits. The Windows PR lane builds from cold cache. |
| Windows ML Drift Vulkan version initialization | Retire the owner carry. Upstream `e88157cd` applies the identical `static_cast<uint32_t>(-1)` fix. The Windows build verifies the archive pin, upstream command, Bazel output tree hash, and header postimage. |
| Windows ML Drift anonymous file mapping | Add ([#154](https://github.com/leehack/litert-lm-native/issues/154)). Map the current size of the weight-cache file even if a live engine still holds a smaller mapping. |
| Windows ML Drift MMapHandle swap and leak | Add ([#159](https://github.com/leehack/litert-lm-native/issues/159)). Swap `file_mapping_` with the view and close it even when `MapViewOfFile` fails. Apply after the anonymous mapping carry. |
| Spatial tensor staging | Retire the owner backport. LiteRT 2.4.1 includes [`aa9e40cd`](https://github.com/google-ai-edge/LiteRT/commit/aa9e40cd5e2d892b3a5d8579a7ec6faa696e321e). The build verifies the WebGPU and Vulkan source digests. |

## Spatial-staging comparison

The packaged macOS arm64 runtimes ran the
[#2134 regression probe](https://github.com/leehack/llamadart/issues/2134)
on an Apple M4 Max with eight parallel CPU workload workers. All three GPU
lanes reported Metal and sampler lookahead. The model was the corrected
Qwen3-0.6B bundle with SHA-256
`c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108`.

| Runtime | Arithmetic exact | Montréal exact | Dawn validation errors |
| --- | ---: | ---: | ---: |
| `v0.19.1-6`, old unpatched | 125/200 | 158/200 | 18 |
| `v0.19.1-7`, old patched | 200/200 | 200/200 | 0 |
| Local `v0.20.1` with upstream staging | 200/200 | 200/200 | 0 |

The old patched and candidate CPU controls each returned 100/100 exact per prompt.

The source-built candidate dylib SHA-256 was
`cd60a66c3e771f261c3c767cf4b7d680248354d8c48abe070492ffc58ab1e85b`.
CPU checks passed the C API and bridge ABI checks, Qwen inference, text LoRA
refusal, CPU thread configuration, and the Moonshine and Whisper ASR smokes.

### Token usage (#91)

A local macOS arm64 build of the usage carry passed `tools/litert_lm_usage_smoke.py`
with Qwen3-0.6B (SHA-256
`555579ff2f4fd13379abe69c1c3ab5200f7338bc92471557f1d6614a6e5ab0b4`) and
Gemma 4 E2B. Greedy natural turns of 549 and 50 tokens reproduced as natural
stops at caps of 550 and 51 and as cutoffs at 549 and 50. Prompt counts equal
the tokenized rendered turn plus the start token. Blocking sends match streams,
a failed send is unavailable, and a cancelled turn keeps its partial counts.
With Gemma 4 E2B MTP speculative decoding enabled, the output and counts match
the non-speculative run. Both chained Android source orders were checked on the
v0.20.1 tree: automatic GPU, finish reason, usage, then NPU observation.

NPU bundles still need ahead-of-time bytecode or a configured compiler plugin.
Upstream no longer derives the compiler plugin directory from the dispatch
directory. The NPU executor adds context save/restore and multi-token rollback.
Android GPU qualification is pending for this baseline.

### Android NPU placement (#137)

The shipped Android arm64 runtime `v0.20.1-5` passed direct C ABI placement
checks on Pixel 11 Pro (Tensor G6), Pixel 10 (Tensor G5), Galaxy S23 through S26
(Snapdragon SM8550, SM8650, SM8750 and SM8850, respectively), and Galaxy Tab S10+
(MediaTek Dimensity 9300+, MT6989). The Tensor G6 llamadart harness also passed
17/17 cases. See the [device and model table](android_npu_placement.md#v0201-5-hardware-qualification).

The Gemma 4 E2B Tensor G5 bundle requires a newer edgetpu driver than the farm's
Pixel 10 has (graph version 7 required, up to 6 supported). The Gemma 3 1B G5
bundle passed on that device. MT6991 and MT6993 were untested, as was the
llamadart public API on Qualcomm, MediaTek and Tensor G5.

### Windows ML Drift anonymous file mapping (#154)

Verified on GCE `w154-win-l4` (`asia-east1-a`, `g2-standard-8` + NVIDIA L4,
Windows Server 2022 Datacenter `10.0.20348`, NVIDIA GRID `621.40` WDDM, Direct3D
12) comparing `v0.20.1-3` (`LiteRtLm.dll` SHA-256
`459c29a210cb6afa83e578fe17f4a71fbba3e80862471f2607511cdef51babb6`, pre-PR #156)
against `v0.20.1-4` (`LiteRtLm.dll` SHA-256
`e0a6278cd3efd2e57dd16ce95f91f81a9cb58ded50113ebf1789e63e331a06c0`, with
`litert-windows-anonymous-mmap`). Both target LiteRT `28e1e805` and ran
`Qwen3.5-0.8B_int8.litertlm` (SHA-256
`684d4d34adf7176eb47f6026ff65c33d42584737254e5524a8d1ad62edc21b98`, golden
prompt output `"\n1.\n2.\n3.\n4.\n5.\n6.\n7.\n8."`):

- **Non-concurrent weight-cache growth (observer pins named section + view at
  `734,611,504` bytes while process `A` grows the file to `751,913,928` bytes
  and exits, then sequential process `B` loads with the `llamadart` lock
  active):** `v0.20.1-3` `A` passed (`163.7 s`, exit `0`) while sequential `B`
  failed (exit `1`; `Load()` could not map past the pinned section, fell back
  to `StartBuild` `O_TRUNC`, and failed at `cache_builder.cc:111` with
  `Invalid argument`). `v0.20.1-4` `A` (`167.3 s`) and sequential `B` (`168.6 s`)
  both exited `0` (`2/2` passed, golden output, 0 `Access is denied`) because
  `Load()` opened an anonymous mapping without falling back to `O_TRUNC`.
- **Two-process cold shared cache (`B` +20 s, `llamadart` lock bypassed):**
  `v0.20.1-3` failed 2/2 on `B` with `Could not map file (..._mldrift_weight_cache.bin): Access is denied.` (`mmap_handle.cc:165` → `cache_builder.cc:189`).
  `v0.20.1-4` passed 2/2 (`4/4` processes returned golden output, 0 `Access is denied`; `3` and `4` `DATA_LOSS` program-cache warnings on `B` remain from upstream unlocked writes).
- **Two-process cold cache with `llamadart` creation lock active (`v0.20.1-4`):**
  passed `2/2` on explicit `cacheDir` and `2/2` on default next-to-model cache
  (`0` `Access is denied`, golden output).
- **Windows GPU validation profiles (`v0.20.1-4` portable bundle):**
  `chat-litert-gpu` (`Qwen3-0.6B.litertlm`, SHA-256
  `c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108`),
  `qwen35-litert-gpu` (`Qwen3.5-0.8B_int8.litertlm`), and `gemma4-litert-gpu`
  (`gemma-4-E2B-it.litertlm`, SHA-256
  `181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c`) each passed
  `17/17` functional cases (`0` FAIL/ERROR, `0` `Access is denied`, `0` Dawn
  sync errors; `accelerator_evidence_missing` on Direct3D 12 per
  [llamadart#1019](https://github.com/leehack/llamadart/issues/1019)).

### Windows ML Drift mapping handle ownership (#159)

Before Bazel, the Windows x64 PR job compiles the pinned ML Drift mapping
sources with MSVC. The qualifier uses real Win32 mappings and handle counts.
It requires the anonymous-mapping-only baseline to fail, both carries
together to pass, and each individual lifecycle regression to fail.

## Workaround inventory

This is the [#19](https://github.com/leehack/litert-lm-native/issues/19)
inventory for v0.20.1. Each source carry is a `upstream.sourcePatches` id in the
schema 2 manifest published with every release; the Dawn rollback is an
`upstream.prebuiltOverrides` record. The checked-in root `manifest.json` is a
placeholder that `tools/package_release.py` overwrites when packaging, not
release provenance.

| Workaround | Manifest record | Upstream state | Retire when |
| --- | --- | --- | --- |
| ASR C ABI bridge | `abi.asrBridge` | No upstream ASR C API ([LiteRT-LM#3058](https://github.com/google-ai-edge/LiteRT-LM/issues/3058)) | A tagged upstream ASR C ABI offers push PCM, backpressure, reset and cancel, and llamadart migrates. `has_asr_bridge` fails closed after v0.20.1. |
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
| XNNPACK PF32 SME2 rollback ([#82](https://github.com/leehack/litert-lm-native/issues/82)) | `xnnpack-pf32-sme2` | [XNNPACK#11789](https://github.com/google/XNNPACK/issues/11789) open; v0.20.1 pins XNNPACK `d89ef666` | A tagged release pins a fixed XNNPACK and M4 Max multithreaded f32 runs are deterministic. |
| XNNPACK PQS8/QC4W SME2 opt-out ([#84](https://github.com/leehack/litert-lm-native/issues/84)) | `xnnpack-pqs8-qc4w-sme2` | [XNNPACK#11793](https://github.com/google/XNNPACK/issues/11793) open | A tagged release pins an XNNPACK with a single-row SME2 kernel and SME2 decode speed matches. |
| Linux XNNPACK fresh cache ([#116](https://github.com/leehack/litert-lm-native/issues/116)) | `litert-xnnpack-fresh-cache` | Not yet reported to LiteRT; see [the facts below](#linux-xnnpack-cache-delete-stall) | A tagged LiteRT avoids the zero-length truncate on fresh caches or publishes caches atomically, and a cold Linux ext4 delete takes under 500 ms. |
| Windows C API file descriptor macro | `windows-engine-fd` | v0.20.1 `c/engine.cc` still has an `#ifdef` inside a macro argument | Upstream removes the directive from the macro argument. |
| Windows ML Drift anonymous file mapping ([#154](https://github.com/leehack/litert-lm-native/issues/154)) | `litert-windows-anonymous-mmap` | [LiteRT#12852](https://github.com/google-ai-edge/LiteRT/issues/12852) open | A tagged LiteRT passes `nullptr` to `CreateFileMappingA` in `MMapHandle::Map`. |
| Windows ML Drift MMapHandle swap and leak ([#159](https://github.com/leehack/litert-lm-native/issues/159)) | `litert-windows-mmap-handle` | Tracked in the owner repository | A tagged LiteRT swaps `file_mapping_` with the view, closes it when the view is null, and passes the Windows MMapHandle qualifier. |

Retired by v0.20.0 or v0.20.1: the iOS Metal accelerator framework path (static
Metal is linked), spatial tensor staging (LiteRT `aa9e40cd`), and
`windows-ml-drift-vulkan-version` (upstream `e88157cd`).

### Linux XNNPACK cache delete stall

Facts for the LiteRT report that would retire `litert-xnnpack-fresh-cache`
([#116](https://github.com/leehack/litert-lm-native/issues/116),
[#131](https://github.com/leehack/litert-lm-native/pull/131)):

- `MMapWeightCacheProvider::StartBuild` opens a path-owned cache with
  `O_CREAT | O_TRUNC`, and `WeightCacheBuilder::Start` calls `ftruncate(0)`
  again (`tflite/delegates/xnnpack/weight_cache.cc`). With ext4
  `auto_da_alloc`, writing roughly 600 MB after a zero-length truncate makes
  the final release flush synchronously.
- On GCE e2-standard-4, Ubuntu 24.04 x64, pd-balanced ext4, Qwen3-0.6B: a cold
  CPU engine delete took a 3.758 s median against 109 ms warm. 3.650 s was the
  final cache `munmap`.
- The carry opens a new Linux cache with `O_CREAT | O_EXCL` and skips the
  truncate for it: cold delete fell to 110 ms. An existing cache and a
  caller-supplied descriptor keep the upstream truncate, so rebuilding a stale
  cache still takes about 3.8 s.
- `xnnpack_delegate.cc` rewrites the index in place on the mapped file, so
  dropping the truncate for existing files would expose the published cache to
  interrupted writes. The full fix is atomic publication of a synced private
  file, which belongs upstream.

Not measured: Linux arm64 timing and power-loss recovery.
