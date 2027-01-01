# LiteRT-LM v0.21.0 qualification

The source-build baseline is [LiteRT-LM v0.21.0](https://github.com/google-ai-edge/LiteRT-LM/releases/tag/v0.21.0)
at `a38b9962f8f24a65b23d2d870770e43d7da2c8f6`, moved from `v0.20.2`
(`5a1cfa11`). C API `1.2.0` adds to the `1.1.0` surface and removes the three
model-sync setters listed below. Tracked in
[#171](https://github.com/leehack/litert-lm-native/issues/171) (executes
[#140](https://github.com/leehack/litert-lm-native/issues/140)).

| Build dependency | v0.20.2 | v0.21.0 |
| --- | --- | --- |
| LiteRT | `28e1e805d5abc7ecd1951f8cf0fbde739cd6f709` | `e12b78b3e474e4e6f35cb9d15258d3f4b6d9c765` |
| TensorFlow | `5c0b7a5946f0f485e3a532b2a00e03f42a6e14c1` | `2b1a2b68725aa6363c5d6c31ab131eb489a9e124` |
| ML Drift | `1b18771f44c0be3d972847b31a80f6dc3d6964b5` | `22c0ba79714537e735efaa5cbb79589f066d5c95` |
| XNNPACK | `d89ef6669a14db203b3b7935b1b3862cb63fb6df` | `3d9b1d60035b59d6808abe82ca1ae5bfc05df5a0`, now declared by upstream with `third_party/xnnpack/windows_arm64.patch` |

## Upstream changes that retire owner code

- Upstream deleted `third_party/litert/litert.patch` and its ML Drift patches.
  The WORKSPACE patcher now inserts the LiteRT carry list into upstream's own
  declaration and appends the XNNPACK owner patches to upstream's XNNPACK
  declaration. The pinned ML Drift archive includes the Metal buffer-limit fix,
  so the vendored `metal_buffer_limits.patch` fixture was removed. The v0.21.0-1
  source build adds the audited ML Drift weights-description carry and verifies
  both patched files on Android, Linux, Windows, macOS and iOS.
- Upstream deleted the FST constraint provider (`enable_fst_constraints`,
  `LITERT_LM_FST_CONSTRAINTS_DISABLED`, `libGemmaModelConstraintProvider.*`).
  The iOS and macOS policies, prebuilts, XCFrameworks and manifest no longer
  carry or tolerate it; any provider file in a runtime directory or SPM archive
  fails packaging.
- Windows builds select `--config=windows_x86_64`, which now owns `/arch:AVX2`.
- TensorFlow's `rules_android` repository rules run `patch_cmds` through a bare
  `bash`, which Windows resolves to the WSL launcher on CI runners. The WORKSPACE
  patcher adds a `patch_cmds` entry to the `org_tensorflow` archive so
  `third_party/repo.bzl` uses `BAZEL_SH`, as native `http_archive` does.
  Repository setup fails if the patch cannot replace exactly one audited call.

## Android API floor rebuild

The planned `v0.21.0-2` rebuild sets the Android arm64 and x64 target to API 28
to fix the Android 10 load failure in
[#179](https://github.com/leehack/litert-lm-native/issues/179). The
[Android ELF guard](platform_strategy.md#android-api-28-binary-floor) checks
the API note, Bionic versions, unwinder visibility and NDK symbol closure.
The rebuild requires fresh runtime qualification.

## Tool-call constraint probe rebuild

The planned v0.21.0-3 rebuild adds the owner [tool-call constraint probe](../README.md#tool-call-constraint-probe)
with ABI version 1. It uses upstream conversation config, model processors and
LLGuidance at the v0.21.0 source pin.

Desktop CI checks both probe exports and runs the CPU probe on the pinned
Qwen3-0.6B model. It requires Unimplemented for valid default, auto and required
choices, and InvalidArgument for malformed declarations or choices. The macOS
PR qualification job also runs the supported smoke on checksum-pinned
FunctionGemma 270M. It requires Ok for valid default, auto and required choices,
and InvalidArgument when a forced choice names an undeclared tool. The local
Gemma 4 E2B CPU control exercises the same cases.

## ELF symbol isolation rebuild

Android and Linux source builds use the owner ELF allowlist to keep bundled
libraries private while preserving the public C and bridge ABI. Model-free
linker and loader controls run in CI. Candidate qualification includes the
Android OpenSSL 3 load-order and llama.cpp binding controls, then Android
OpenCL, WebGPU and vendor NPU execution.
[ELF policy and verification](elf_symbol_visibility.md)

A local Ubuntu 24.04 x64 source build of `libLiteRtLm.so` (SHA-256
`18507374c5e819c6013bb56fc8a7c0de1d6937bfb4344cc91b9fd6dbdc2edbc0`)
kept all 336 ABI exports and removed the other 44,039 dynamic names present in
v0.21.0-3. Its glibc requirement was 2.38. The loader reached system OpenSSL
and zlib and the test application's Oniguruma provider after global runtime
loading. The Qwen3-0.6B CPU chat smoke answered `4` on both builds.

The local Android arm64 source build (SHA-256
`c9fca8b3ed127ce0570b6e0aa2389251432ab1b84f2b2641ddfbdddc86cc1519`)
kept the same 336 exports and all 14 checked sampler functions as local
`.symtab` functions. The API floor, 16 KB alignment and WebGPU teardown
checks passed. In an Android 14 Bionic container, OpenSSL 3.5.4 worked in
all four loading orders, three times each. The published v0.21.0-3 arm64
runtime crashed on all six runs that loaded it before OpenSSL, including the
`dlclose` control. After the rebuild, the six llama.cpp and GGML libraries
had zero pointers into LiteRT-LM's mappings, down from 6,719 in the same
container.

## C API 1.2 admission

`required_c_api_symbols` adds, from `v0.21.0`:

| Symbol | Header |
| --- | --- |
| `litert_lm_stream_chunk_get_finish_reason` | `c/conversation.h` |
| `litert_lm_stream_chunk_get_executor_stats_json` | `c/conversation.h` |
| `litert_lm_stream_chunk_get_status_code` | `c/engine.h` |
| `litert_lm_conversation_optional_args_set_has_pending_message` | `c/conversation.h` |
| `litert_lm_benchmark_info_get_init_to_first_token_time_in_second` | `c/engine.h` |
| `litert_lm_experimental_engine_settings_set_gpu_use_ir_model`, `_set_head_chunked_attention_mib`, `_set_kv_cache_type` | `c/experimental.h` |
| `litert_lm_experimental_decision_engine_create`, `_create_from_engine`, `_decide`, `_delete` | `c/decision_engine.h` |

Upstream removed `litert_lm_model_sync_options_set_clean`,
`litert_lm_model_sync_options_set_check_disk_space` and
`litert_lm_model_sync_options_set_allow_offline_fallback`. llamadart references
none of these setters.
Upstream added Apple CoreAI and minimum-vision-token embedding setters; they
are out of scope. `LiteRtLmStreamChunk` now carries `finish_reason` and
`executor_stats_json`, and the bridge reads the end of a turn through
`IsEndOfTurnMessage()`.

Upstream finish reasons are `stop` (a stop token or the output budget),
`max_tokens` (the context window filled) and `appended`. The carry keeps the
bridge able to tell a stop token from the output budget.

Upstream's SentencePiece patch now also admits a `"\0\0"` NORMAL BPE piece
(v0.20.2 admitted only `"\0"`). The tokenizer qualifier accepts that piece and
rejects three NULs, a NUL with other bytes, wrong piece types and wrong model
types as before.

## Carry inventory

The v0.21.0-1 source baseline has 58 records across 15 carry IDs. The
published v0.21.0 has 56 records across 14 carry IDs. Validate its inventory
at the native commit its manifest records, as specified in the
[release protocol](release_protocol.md).

| Carry | Disposition |
| --- | --- |
| `stream-finish-reason`, `stream-usage`, `npu-placement-observation` (LiteRT-LM half), `npu-resolved-settings` | Rebased onto v0.21.0 sources; patch files renamed `*_v021.patch` |
| `android-automatic-gpu`, `litert-xnnpack-fresh-cache` | Rebased; patch files keep their `_v020` names |
| `npu-placement-observation` (LiteRT half), `android-qwen3-gpu-safety`, `huggingface-token-bytes`, `xnnpack-pf32-sme2`, `xnnpack-pqs8-qc4w-sme2` | Source identities re-recorded against the new LiteRT, XNNPACK and LiteRT-LM revisions |
| `asr-untimed-overlap`, `litert-opencl-device-record`, `litert-windows-anonymous-mmap`, `litert-windows-mmap-handle` | Unchanged preimages and postimages |
| `ml-drift-weights-description-init` | Carries the upstream initialization fix against ML Drift `22c0ba79` |

`runtime/executor/BUILD` takes three carries in order: `android-automatic-gpu`,
then `npu-placement-observation`, then `npu-resolved-settings`; each preimage is
the previous carry's postimage.

The ASR bridge is admitted for `v0.21.0` (`ASR_BRIDGE_LAST_QUALIFIED_BASELINE`).
Its Bazel targets exist and the Omni header changes are additive. The
`moonshine.h`, `parakeet_*.h` and `tinygemma_asr.h` headers changed upstream;
the bridge builds and the model-free ASR suites run in PR qualification. The
packaged real-model ASR smoke on Linux x64, Windows x64 and macOS arm64 is the
real-model proof.

## Release provenance

Upstream `v0.21.0` publishes the Apple runtime archives and CLI binaries, so
the candidate declares `officialUpstreamAssets: true` and requires five
official assets: `CLiteRTLM.xcframework.zip`, `CLiteRTLM_mac.xcframework.zip`,
`litert_lm_c_api-1.2.0.zip`, `litert_lm_main.android_x86_64` and
`litert_lm_main.linux_x86_64`. Apple SPM archives are built from the
provider-free source runtimes.

## Evidence

| Check | Result |
| --- | --- |
| Tooling unit tests | See the pull request |
| Eight-target PR qualification | See the pull request |
| v0.21.0-1 CI candidate GPU qualification | 17/17 on each of three physical iPhones and macOS arm64 chat smoke passed. [Device and release receipts](v0210_device_evidence.md#ci-built-v0210-1-gpu-qualification). |
| Real-model CPU and ASR smokes (Linux x64, Windows x64, macOS arm64) | See the pull request |
| M4 Max Gemma 4 E2B chat, usage and finish reason, CPU and GPU | PASS on CPU and GPU. The assembled PR candidate includes the Dawn dylib required for GPU initialization. |
| M4 Max YNNPACK A/B | PASS. Qwen3-0.6B dynamic INT4 selected YNNPACK in auto mode. All 5/5 paired trials returned byte-identical output. Median decode was 162.56 tok/s in auto mode and 81.74 tok/s with YNNPACK compiled out. |
| GCE ext4 Linux XNNPACK cold delete | PASS. Immediate engine deletion took 119, 277 and 227 ms with fresh caches, below 500 ms in all three trials. |
| GCE ext4 Linux XNNPACK stale rebuild ([#116](https://github.com/leehack/litert-lm-native/issues/116)) | PRE-EXISTING teardown stall. A matched ext4 rerun measured 3.65–4.74 s on v0.20.2 and 3.71–3.74 s on v0.21.0. |
| GCE Windows L4 D3D12 and ML Drift mapping | PASS. Qwen3-0.6B and Gemma 4 E2B returned `4` cold and warm, with 2/2 and 4/4 warm program restores and zero mapping access errors. |
| macOS GPU warm reload ([#161](https://github.com/leehack/litert-lm-native/issues/161)) | PRE-EXISTING. The candidate and all three v0.20.2 repetitions restored 2/12 programs, logged ten `DATA_LOSS` rebuilds, and grew the program cache by about 530 MB. |
| DDP Pixel 9 Pro and Galaxy S24 OpenCL | PASS. Qwen3-0.6B and Gemma 4 E2B each returned `4` twice on both named devices. The runtime recorded Mali-G715 and Adreno 750 hardware OpenCL. |
| DDP Pixel 11 Pro Tensor G6 NPU | PASS. Native admission and completed primary-model dispatch both succeeded, and Gemma 4 E2B returned `4`. |
| DDP iPhone 18 Pro native inference | GPU REGRESSION. v0.21.0 GPU engine creation failed (`UNKNOWN (2): Failed to modify graph with delegate`, 1 PASS, 15 ERROR, 1 NOT_RUN). The matched v0.20.2 GPU baseline and v0.21.0 CPU control each passed 17/17 cases. [XCTest provenance and receipts](v0210_device_evidence.md#matched-gpu-baseline-and-cpu-control). |
| MedGemma 2 E4B | Deferred to [#141](https://github.com/leehack/litert-lm-native/issues/141) |

See the [hardware receipts](v0210_device_evidence.md) for inputs, commands and
measurements. For [#19](https://github.com/leehack/litert-lm-native/issues/19),
the fresh-cache carry still covers the Linux cold-delete path. [#116](https://github.com/leehack/litert-lm-native/issues/116)
still tracks stale rebuilds and its other open checks. [#161](https://github.com/leehack/litert-lm-native/issues/161)
still reproduces. The Android Dawn rollback retirement test requires a build
without the rollback.

Windows ARM64, Apple CoreAI NPU, Qwen4 and EmbeddingGemma-biomed are out of
scope for this baseline.

## Workaround inventory

This is the [#19](https://github.com/leehack/litert-lm-native/issues/19)
inventory for the v0.21.0-1 source baseline. The 15 active source carry IDs are recorded in
`upstream.sourcePatches`. The Dawn rollback and ASR bridge have their own
manifest fields.

| Workaround | Manifest record | Upstream state | Retire when |
| --- | --- | --- | --- |
| ASR C ABI bridge | `abi.asrBridge` | No upstream ASR C API ([LiteRT-LM#3058](https://github.com/google-ai-edge/LiteRT-LM/issues/3058)) | A tagged upstream ASR C ABI offers push PCM, backpressure, reset and cancel, and llamadart migrates. `has_asr_bridge` requires requalification after v0.21.0. |
| Untimed ASR overlap alignment | `asr-untimed-overlap` | [Unposted draft](asr_untimed_overlap_upstream_issue.md) | A tagged equivalent passes the model-free negative suite and packaged real-model proof. |
| Stream finish reasons ([#78](https://github.com/leehack/litert-lm-native/issues/78)) | `stream-finish-reason` | C API 1.2 reports `stop` for both a stop token and the output budget, and `max_tokens` for a full context | Upstream distinguishes a stop token from the output budget. |
| Per-turn token usage ([#91](https://github.com/leehack/litert-lm-native/issues/91)) | `stream-usage` | C API 1.2 adds executor statistics (`litert_lm_stream_chunk_get_executor_stats_json`), not exact per-turn counts | Upstream reports per-turn prompt and completion counts without stop tokens, including cancelled turns. |
| Android NPU placement and turn progress ([#137](https://github.com/leehack/litert-lm-native/issues/137)) | `npu-placement-observation` | No upstream equivalent | Upstream reports primary-graph admission and completed NPU dispatch. |
| Resolved NPU settings ([#136](https://github.com/leehack/litert-lm-native/issues/136)) | `npu-resolved-settings` | No C API reports resolved NPU options; the resolution log needs debug logging the C API cannot enable ([LiteRT-LM#4826](https://github.com/google-ai-edge/LiteRT-LM/issues/4826) open) | A tagged upstream reports the resolved NPU executor options and warns when `LlmNpuExecutorMetadata` is absent. |
| Android OpenCL device record ([#148](https://github.com/leehack/litert-lm-native/issues/148)) | `litert-opencl-device-record` | No runtime log names the OpenCL device LiteRT creates; WebGPU logs `Selected adapter:` | A tagged LiteRT logs the created OpenCL device name, vendor and type at info level, and llamadart no longer reads the record. |
| GPU buffer-limit errors ([#187](https://github.com/leehack/litert-lm-native/issues/187)) | `litert-gpu-buffer-limit-status` | LiteRT returns a generic graph failure after delegate initialization fails. | A tagged LiteRT preserves the status at all log levels and passes the host regression and Galaxy S24 controls in the [carry audit](upstream_patch_audit.md#187-gpu-buffer-limit-errors-during-engine-creation). |
| Android Qwen3 GPU preflight | `android-qwen3-gpu-safety` | The C API enters the engine factory without refusing affected devices | Upstream fails safely on affected Android GPUs. |
| Android automatic GPU backend | `android-automatic-gpu` | Upstream BUILD forces the WebGPU define in executors | Upstream links OpenCL and WebGPU accelerators and samplers together. |
| Android Dawn rollback | `prebuiltOverrides` | [LiteRT-LM#2202](https://github.com/google-ai-edge/LiteRT-LM/issues/2202) open; kept for v0.21.0 because the Pixel 9 Pro (Mali-G715) run without it has not been repeated | Repeated Gemma 4 and Qwen GPU runs pass on Pixel 9 Pro (Mali-G715) without the rollback. |
| Hugging Face grammar token bytes ([#100](https://github.com/leehack/litert-lm-native/issues/100)) | `huggingface-token-bytes` | No upstream ByteLevel inversion or whitespace bound | A tagged release exposes ByteLevel bytes with whitespace and depth guards, and the Qwen3 schema qualifier passes. |
| XNNPACK PF32 SME2 rollback ([#82](https://github.com/leehack/litert-lm-native/issues/82)) | `xnnpack-pf32-sme2` | [XNNPACK#11789](https://github.com/google/XNNPACK/issues/11789) open; v0.21.0 declares XNNPACK `3d9b1d60` | A tagged release pins a fixed XNNPACK and M4 Max multithreaded f32 runs are deterministic. |
| XNNPACK PQS8/QC4W SME2 opt-out ([#84](https://github.com/leehack/litert-lm-native/issues/84)) | `xnnpack-pqs8-qc4w-sme2` | [XNNPACK#11793](https://github.com/google/XNNPACK/issues/11793) open | A tagged release pins an XNNPACK with a single-row SME2 kernel and SME2 decode speed matches. |
| Linux XNNPACK fresh cache ([#116](https://github.com/leehack/litert-lm-native/issues/116)) | `litert-xnnpack-fresh-cache` | See the [Linux cache-delete stall record](v0201_qualification.md#linux-xnnpack-cache-delete-stall) | A tagged LiteRT avoids the zero-length truncate on fresh caches or publishes caches atomically, and a cold Linux ext4 delete takes under 500 ms. |
| Windows ML Drift anonymous file mapping ([#154](https://github.com/leehack/litert-lm-native/issues/154)) | `litert-windows-anonymous-mmap` | [LiteRT#12852](https://github.com/google-ai-edge/LiteRT/issues/12852) open | A tagged LiteRT passes `nullptr` to `CreateFileMappingA` in `MMapHandle::Map`. |
| Windows ML Drift MMapHandle swap and leak ([#159](https://github.com/leehack/litert-lm-native/issues/159)) | `litert-windows-mmap-handle` | Tracked in the owner repository | A tagged LiteRT swaps `file_mapping_` with the view, closes it when the view is null, and passes the Windows MMapHandle qualifier. |
| Apple10 fp16 GPU engine creation ([#175](https://github.com/leehack/litert-lm-native/issues/175)) | `ml-drift-weights-description-init` | Fixed upstream in [ML Drift `f28d46ad`](https://github.com/google-ai-edge/ml-drift/commit/f28d46ad9b68abaac3bfed4698d2ffed26d8a129) | An upstream LiteRT-LM tag pins ML Drift containing the fix. |
