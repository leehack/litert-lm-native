# LiteRT-LM v0.20.1 qualification

PR builds target [LiteRT-LM v0.20.1](https://github.com/google-ai-edge/LiteRT-LM/releases/tag/v0.20.1)
at `12e5b6543934ee7a8707dbf8b8093dd232ce52d9`. The native stable release
identity is `v0.20.1`. The C API version is `1.1.0`.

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
| Linux XNNPACK fresh cache | Keep and repin the LiteRT cache files. |
| XNNPACK PF32 and PQS8/QC4W | Keep in order. The new XNNPACK commit changes `gemm-config.c` digests. The three PF32 kernel files retain their digests. |
| Windows TensorFlow Android rules | Use TensorFlow's `build_bazel_rules_android` v0.1.1 declaration. It has no repository shell edits. The Windows PR lane builds from cold cache. |
| Windows ML Drift Vulkan version initialization | Restore the four explicit unsigned casts from the prior ML Drift pin. The Windows build verifies the patched header in Bazel's resolved ML Drift archive. |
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
Tensor G6, Qualcomm, MediaTek, and Android GPU qualification are pending for
this baseline.
