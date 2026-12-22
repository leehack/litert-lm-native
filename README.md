# litert-lm-native

Native and web distribution pipeline for Google LiteRT-LM artifacts.

## Purpose

This repository owns the platform-specific LiteRT-LM runtime payload consumed
by Dart, Flutter, and other wrappers. It intentionally stays independent from
`llamadart` so the artifacts can be reused outside the Dart package.

Responsibilities:

- Track upstream `google-ai-edge/LiteRT-LM` releases.
- Fetch or build native LiteRT-LM libraries per platform.
- Preserve upstream LiteRT-LM's C runtime ABI as the FFI boundary.
- Embed the small LiteRtLmBridge callback helper into runtime libraries used by
  asynchronous FFI clients.
- For LiteRT-LM 0.16+, expose the upstream C++ ASR session through a narrow,
  versioned C bridge because the released upstream C ABI omits speech engines.
- Package web assets around official LiteRT-LM/LiteRT.js distribution paths.
- Publish Apple Swift Package Manager XCFramework zip assets built from the
  same bridge runtimes as the native release payload.
- Publish `manifest.json` and `SHA256SUMS` for deterministic consumers.

The high-level model API, backend router, and model download/cache manager stay
in downstream packages such as `llamadart`.

## Platform Tiers

Tier 1:

- Android arm64
- macOS arm64
- Web

Tier 2:

- iOS arm64
- Linux x64
- Windows x64

Tier 3:

- Linux arm64
- Android x86_64
- Simulator builds

macOS x86_64 is not published. Upstream LiteRT-LM ships the Gemma model
constraint provider for macOS arm64 only, and an x86_64 `libLiteRtLm` leaves
those entry points unresolved, so dyld aborts any process that loads it
([#72](https://github.com/leehack/litert-lm-native/issues/72)). Published
macOS XCFrameworks from `v0.13.1` through `v0.18.0` contain that unloadable
x86_64 slice. Later releases ship arm64-only macOS runtimes and XCFramework
slices; consumers must exclude x86_64 or report LiteRT-LM as unsupported on
Intel Macs.

Acceleration is platform-specific. Android and macOS are the primary paths for
GPU/NPU validation; web should use JavaScript interop instead of FFI.

## Repository Layout

- `bin/`: generated release payloads by platform and architecture.
- `web/`: web package scaffold for JS/Wasm/WebGPU/WebNN integration.
- `tools/fetch_upstream.py`: resolves and downloads upstream release assets.
- `tools/build_upstream_runtime.py`: builds upstream LiteRT-LM C runtime
  libraries from tagged source with Bazel/Bazelisk through the repo-owned
  `native/bridge` Bazel package, embeds LiteRtLmBridge symbols into
  source-built runtime libraries, applies the scoped iOS framework-path
  compatibility rewrites required by upstream's dynamic Metal loaders, and
  stages them for release. The rewrites apply only to the extracted build tree;
  upstream sources are not vendored here. Local upstream checkouts may retain
  Git LFS pointers
  for link-time dependencies; the build resolves those objects from upstream
  media URLs and verifies their embedded size and SHA-256 first.
  `--source-root` accepts a tree with the carried `WORKSPACE` and stock sources
  or the requested platform's prepared sources, and rejects partial or
  incompatible carries with a fresh `--source-root` error.
- `tools/package_ios_runtime.py`: extracts official upstream
  `CLiteRTLM.xcframework` slices when present, or wraps source-built iOS
  `libLiteRtLm.dylib` outputs when upstream no longer publishes the archive.
  It stages `LiteRtLm.framework`, `CLiteRTLM.framework`, and any required
  companion frameworks.
- `tools/package_macos_runtime.py`: extracts official upstream
  `CLiteRTLM_mac.xcframework` slices when present, or wraps source-built macOS
  `libLiteRtLm.dylib` outputs when upstream no longer publishes the archive.
  The compatibility `libCLiteRTLM_mac.dylib` re-exports the primary runtime.
- `tools/package_apple_xcframeworks.py`: packages iOS framework wrappers and
  macOS bridge wrappers as SPM-compatible XCFramework zip assets.
- `tools/apple_privacy_manifest.py`: holds the audited Apple privacy
  declaration per framework and validates the manifests in XCFramework zips.
- `tools/package_release.py`: builds local manifest and checksums.
- `tools/validate_artifacts.py`: validates manifest, checksums, and layout.
- `docs/platform_strategy.md`: platform and distribution strategy.
- `third_party/LiteRT-LM`: optional upstream source checkout or submodule.

For the pinned Qwen3 bundle's garbled Unicode output, see the explicit
[model tokenizer repair](docs/qwen3_tokenizer_repair.md).

## Local Workflow

Inspect the latest upstream release:

```bash
python3 tools/fetch_upstream.py --latest --metadata-only
```

Download upstream release assets:

```bash
python3 tools/fetch_upstream.py --latest
```

Generate release metadata for local `bin/` and `web/dist/` contents:

```bash
python3 tools/package_release.py \
  --upstream-tag v0.12.0 \
  --upstream-commit ffed38adbc33509480b5340e5173638bc20a68ff \
  --compatibility-tag v0.12.0 \
  --release-tag v0.12.0 \
  --native-commit "$(git rev-parse HEAD)" \
  --official-upstream-assets
python3 tools/validate_artifacts.py
```

## Release Automation

- `Validate`: validates package metadata and checks Python/web tooling on
  pushes and pull requests.
- `Native Build & Release`: prepares or explicitly publishes an exact upstream
  LiteRT-LM tag/commit and exact native commit.
  It builds upstream C runtime libraries with embedded LiteRtLmBridge symbols for
  Android arm64/x64, iOS arm64/arm64-sim, Linux x64/arm64, macOS arm64, and
  Windows x64, copies upstream `prebuilt/` companion libraries for Android,
  Apple, Linux, and Windows, ships the Visual C++ runtime DLLs the Windows
  runtime imports app-locally, uses official Apple XCFramework archives when
  upstream publishes them, falls back to the source-built Apple runtimes when
  those archives are missing, packages Apple SPM XCFramework zips from the same
  runtime payloads, includes the official upstream release assets, then
  writes a fail-closed schema 2 `manifest.json` plus `SHA256SUMS`, and uploads a prepared
  candidate by default. Publication requires the explicit `publish` input,
  exact-input revalidation, required real-model evidence, draft validation, and
  draft promotion. Stable and stable-rebuild publication must promote a prepared
  candidate with a digest-bound physical iOS GPU `chat-litert-gpu` receipt.
  Existing releases are never edited or overwritten; an exact
  retry after a lost promotion response verifies the immutable published
  transaction and exits without mutation. Draft recovery is restricted to a
  rerun of the original workflow run, so a new dispatch cannot replace another
  run's partial assets.
- `Detect Upstream Release`: is dispatched manually, with read-only permissions. It detects
  and records a consumable stable candidate as `preparation.json`; it never
  dispatches the build and never publishes.

See [`docs/release_protocol.md`](docs/release_protocol.md) for the common stable,
development, rebuild, provenance, rollback, and orchestration contract.

For upstream `v0.15.0`, packaging applies two checksum-pinned Android arm64/x64
corrections. `libLiteRtTopKOpenClSampler.so` comes from upstream commit
`8bee4dddc3794958b4bdd8a3a4ba75bcb71f6fbb` because the tagged binaries omit
three symbols required by `sampler_factory` and otherwise fall back to CPU
sampling. `libwebgpu_dawn.so` comes from the upstream `v0.14.0` commit
`f73637c57f0940b53da184e0d5adfc52a4e55eef` because the tagged v0.15 Dawn
binary produced `VK_ERROR_DEVICE_LOST` on a Mali-G715 during generation, while
the exact v0.14 binary completed the same workload. The release manifest
records the exact override source commits, paths, and checksums, and packaging
rejects sampler libraries that do not expose the full seven-symbol plugin
contract. Upstream `v0.16.0` and same-commit metadata release `v0.16.1` keep the
same checksum-pinned Dawn rollback: the tagged Android arm64 binary reproduced
`VK_ERROR_DEVICE_LOST` on a Pixel 9 Pro,
while the rollback completed the same Gemma 4 GPU workload and exact-answer
gate. The v0.16 sampler binaries do not require the v0.15 sampler override.

Upstream `v0.17.0` also requires the same Dawn correction. Without it,
Qwen3 0.6B and Gemma 4 E2B reproduce Vulkan device loss on Pixel 9 Pro;
changing only `libwebgpu_dawn.so` to the pinned binary restores both GPU
workloads with the v0.17 runtime. See [Android GPU qualification](docs/android_gpu_qualification.md)
for the controlled comparison and coverage limits. Android x64 uses the
corresponding checksum-pinned library, but physical-device evidence is arm64
only. This correction does not claim to fix OpenCL, Qwen3.5 GPU memory failures,
or Apple simulator shader limitations.

## Native Version Management

The published native release tag is the version contract consumed by downstream
package hooks and Swift Package manifests. Stable releases exactly mirror an
upstream `vMAJOR.MINOR.PATCH`; stable rebuilds append compact `-N`.
Development builds use `g<first-12-of-full-upstream-SHA>` and development
rebuilds append the same compact `-N`. Historical `-native.N` releases remain
immutable and consumable but are never emitted again.

The current source builder targets LiteRT-LM v0.21.0. Reproduce an older
release from its native tag and use the tooling at that ref. The released
archives and metadata remain available for existing consumers.

When moving to a new LiteRT-LM tag:

1. Let `Detect Upstream Release` prepare exact inputs, or resolve the exact
   upstream tag/commit and native commit manually.
2. Run `Native Build & Release` with `publication_approval=prepare-only` and
   inspect the candidate manifest and `release-result.json`. Run
   `chat-litert-gpu` on a physical iPhone against this exact CI-built candidate.
3. After separate publication approval, rerun the exact inputs with
   `publication_approval=publish`, `candidate_source` identifying the prepared
   run, attempt, artifact ID and SHA-256, and the digest-bound
   `ios_gpu_device_evidence` receipt. See [exact candidate promotion](docs/release_protocol.md#exact-candidate-promotion).
4. Verify the runtime archives, Apple SPM XCFramework zips, `manifest.json`,
   `release-result.json`, and `SHA256SUMS`. Stable tags require the official
   upstream archives unless listed in the [source-only release policy](docs/release_protocol.md).
5. Update downstream `llamadart` hook pins, SPM URLs, and SPM checksums
   together so native-assets and SPM consumers use the same bridge-enabled
   runtime build.

The exact `native_commit` must already be reachable from `main` and must equal
the commit resolved by the workflow's `--ref` when the dispatch starts. Release
preparation and the final publication recheck both enforce that provenance. A
`--ref main` dispatch therefore uses the exact current `main` OID as
`native_commit`; use an immutable branch or tag resolving to the same commit
when preparing from another retained source ref.

Release-tooling pull requests automatically run a read-only exact-input
qualification. It builds all eight targets and requires checksum-pinned Qwen CPU
inference and ASR real-model smokes on Linux x64, Windows x64, and macOS arm64. It uploads the
runtime/evidence artifacts for review but has no publication input or write
permission.

Pull-request builds restore matching Bazel caches from the default branch by
target, upstream commit and build-script hash. A miss builds from scratch.
Pull requests do not save Bazel caches. Native release builds populate them.
Dispatch [Warm Main Bazel Caches](.github/workflows/warm_bazel_cache.yml) on `main`
to populate the caches for the three macOS runner targets on an exact-key miss.

Pull-request qualification targets upstream `v0.21.0` at
`a38b9962f8f24a65b23d2d870770e43d7da2c8f6`. Consumers must admit C API
`1.2.0` before loading the candidate. See the [v0.21.0 qualification and carry
decisions](docs/v0210_qualification.md). Android C API 1.x source builds
keep bundled protobuf private to the runtime link. See the
[isolation and qualification gates](docs/android_protobuf_isolation.md).

The v0.20 source candidate conservatively refuses the exact Qwen3-0.6B fixture
on the documented Adreno 750 driver tuple, and when this fixture's GPU safety
facts are unavailable or ambiguous. It returns an actionable CPU remedy before
engine creation. A Galaxy S24 running v0.21.0-3 [confirmed the
refusal](docs/v0210_device_evidence.md#galaxy-s24-qwen3-on-published-v0210-3).
The guard does not repair the GPU delegate. This qualification baseline
does not publish a release or move downstream pins. The iOS accelerator path
patch applies to both the v0.17 and v0.18 LiteRT registry layouts, preserving
the framework path and the newer upstream framework-name fallback. See the
[carried-fix audit](docs/upstream_patch_audit.md) for retained fixes and device
qualification gaps. The owner ASR bridge adapts older `ProcessNextChunk` results,
v0.18 OmniSession output and the v0.19 Omni engine to the unchanged C ASR ABI v1.
Unsupported audio output fails explicitly; stream completion emits one final
result before reporting end of stream.

The v0.17 tokenizer compatibility patch preserves Qwen's single NORMAL NUL
piece in BPE's length-aware vocabulary. It does not permit NUL trie keys,
compound-NUL pieces, other piece types, or byte-fallback models. The build
requires the exact audited SentencePiece 0.2.2 archive and fails for review if
that dependency changes. This does not change LiteRT-LM's C-string transport
limitations or modify the model file.

Run the standalone regression qualification in a fresh work directory:

```bash
ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=halt_on_error=1 \
  python3 tools/qualify_sentencepiece_bpe_null.py --work-dir /tmp/qwen-qualification --sanitize
```

It verifies the source and model checksums, reproduces the unpatched failure,
runs upstream tests, checks every Qwen vocabulary mapping, compares token IDs
and decoded bytes with SentencePiece 0.2.0 fixtures, and rejects malformed
variants. The corpus includes multilingual text, whitespace, invalid UTF-8,
special tokens, and leading, interior, trailing, and repeated NUL bytes.

To prepare a corrected package for existing upstream sources without breaking
downstream checksum pins, dispatch the workflow with all exact identities:

```bash
gh workflow run native_release.yml \
  --repo leehack/litert-lm-native \
  --ref main \
  -f release_tag=v0.16.0-3 \
  -f upstream_tag=v0.16.0 \
  -f upstream_commit=924e79c91542761242244e4f1651851f822e4cbb \
  -f upstream_compatibility_tag=v0.16.0 \
  -f native_commit=<exact-litert-lm-native-commit> \
  -f correlation_id=<caller-audit-id> \
  -f publication_approval=prepare-only \
  -f target_platform=all \
  -f target_arch=all
```

After the exact candidate passes physical iOS GPU qualification and receives
publication approval, rerun those inputs with `publication_approval=publish`,
`candidate_source`, and `ios_gpu_device_evidence`. One-shot build and publication
are available only for development tags.

Publication runs automatically after all qualification gates succeed for an explicit
`publication_approval=publish` dispatch on canonical `main`, with `native_commit`
equal to the dispatch SHA. No reviewer environment or release PAT is required;
the isolated publication job uses its job-scoped `GITHUB_TOKEN`.

The release workflow uses upstream's public C API (`c/engine.h`) as the
production FFI boundary. Downstream loaders should bind directly to the runtime
library for the selected platform. Source-built native runtimes are assembled
from a repo-owned Bazel package selected ahead of the upstream source tree with
`--package_path` on Unix-like runners and copied into the extracted source tree
on Windows to avoid Bazel's Windows package-path parser. The workflow does not
edit upstream LiteRT-LM source files in the repository.
LiteRtLmBridge symbols are embedded into the same runtime library surface; no
standalone bridge runtime artifact is part of the release contract. The bridge
exports the `stream_proxy_*` compatibility symbols used by asynchronous
callback loaders. For LiteRT-LM 0.15 and newer, it translates upstream opaque
stream chunks back to the stable text/final/error callback consumed by existing
FFI clients. `stream_proxy_callback_abi_version` lets consumers reject an
incompatible bridge before starting an asynchronous callback.
`litert_lm_native_in_process_litert_abi_version()` returns 1 when the build
compiled LiteRT into the runtime and verified it imports no separate `libLiteRt`
(every v0.19+ build), else 0; treat a missing export as 0. It covers the weight
handoff only, not GPU qualification. See
[`docs/platform_strategy.md`](docs/platform_strategy.md).

LiteRT-LM 0.16 source contains a stateful ASR pipeline but does not publish it
through `c/engine.h` or its official C binaries. Source-built 0.16+ runtimes
therefore also export `litert_lm_asr_*` bridge ABI version 1. It accepts bounded
mono float PCM and returns confirmed/unconfirmed transcript updates with
explicit backpressure, finish, reset, and between-window cancellation. See
[`docs/asr_bridge.md`](docs/asr_bridge.md) for the contract and real-model
smoke. Apple packaging intentionally keeps the source-built runtime for these
tags; an official C-binary wrapper cannot recover omitted ASR C++ objects.

The optional [Android NPU placement ABI](docs/android_npu_placement.md) reports
primary-model partition admission and completed vendor work for an individual turn.
Its optional resolved-settings report shows which handwritten NPU options the
executor took from the model metadata, the engine settings or the defaults.

The engine slot ABI lets a consumer own an engine whose creation may outlive
the code that started it. Probe for all six `litert_lm_native_engine_slot_*`
exports in [the C header](native/bridge/engine_slot.h) and require
`litert_lm_native_engine_slot_abi_version() == 1`. Exported from v0.20.1-2;
earlier binaries lack it, so keep creating engines directly.
`litert_lm_native_engine_slot_create()` returns a slot, and
`litert_lm_native_engine_slot_create_engine(slot, settings)` runs
`litert_lm_engine_create` on the calling thread and keeps the engine in the
slot. Release the owner reference with `litert_lm_native_engine_slot_release`,
which has the `NativeFinalizer` signature: it deletes a held engine, or, when
the create is still running, deletes the engine on the creating thread as soon
as the create returns. After a successful create, take the engine from
`litert_lm_native_engine_slot_engine(slot)` and call
`litert_lm_native_engine_slot_forget(slot)` to own it and release the slot.
Every slot needs one `create_engine` call, which also keeps the slot valid
if the owner is released first; a slot that never gets one stays allocated.

LiteRT-LM v0.20.0 exports `litert_lm_native_text_lora_abi_version()` (1)
and `litert_lm_native_supports_text_lora()` (0). Refuse text adapters unless
both exports are present, the ABI is 1, and support is 1. The upstream session
setter can open an adapter file even though the executor rejects it. See
[`docs/v020_qualification.md`](docs/v020_qualification.md) for the CPU gate.

Apple SPM consumers should depend on the release's direct
`litert-lm-native-apple-*-xcframework-<tag>.zip` assets. The `LiteRtLm`
XCFramework contains the primary iOS runtime and macOS framework wrapper.
`CLiteRTLM` is retained as an iOS compatibility re-export target, and
`CLiteRTLMMac` is retained as a macOS compatibility re-export target. Upstream
`v0.14.0` uses the official consolidated Apple XCFrameworks and does not require
a separate iOS `GemmaModelConstraintProvider` target. Source-built Apple
releases also publish any required companion XCFrameworks. For v0.16 through
v0.18 this includes the iOS `LiteRtMetalAccelerator` and
`LiteRtTopKMetalSampler` modules; their framework-relative loader paths avoid
flat dylibs that App Store bundles cannot ship. v0.19 `LiteRtLm` links its GPU
accelerator and sampler, so neither is needed; releases after `v0.19.1-2` ship
no Metal module. Android v0.19 runtimes after `v0.19.1-4` link both the OpenCL
and WebGPU samplers, because the linked Android GPU accelerator can serve either
backend. Android v0.20.0 source builds keep automatic GPU selection. The
combined accelerator probes OpenCL and uses WebGPU when OpenCL is unavailable.
Releases after `v0.19.1-3` also drop the macOS `libLiteRt` and
`libLiteRtWebGpuAccelerator` dylibs, the iOS loose `libLiteRt` and the matching
`LiteRt` and `LiteRtWebGpuAccelerator` XCFramework zips: v0.19 `LiteRtLm`
embeds LiteRT and never opens them.

The macOS packager embeds the primary framework's private dylib dependencies
inside `LiteRtLm.framework/Versions/A/Dependencies` and rewrites their loader
paths. It rejects missing dependencies or required architecture slices, and
refuses any macOS runtime directory other than `arm64`. The macOS slices of every
XCFramework are `macos-arm64`; release validation fails if a macOS slice or
runtime archive carries another architecture or leaves the Gemma constraint
provider to flat-namespace lookup. The
macOS compatibility shim references the adjacent `LiteRtLm.framework`, so the
assembled app does not need flat copies of the core or its private dependencies.
These packaging changes apply to newly built assets; the published v0.17.0
macOS SPM assets require a corrected release before downstream adoption.

Every framework slice in the SPM assets carries a `PrivacyInfo.xcprivacy`
declaring the required-reason APIs that framework references, and packaging
fails when a declaration and its binary disagree. Assets from `v0.17.0-7` and
earlier carry none. See
[`docs/apple_privacy_manifest.md`](docs/apple_privacy_manifest.md) for the
declared reasons, the call-site audit, and the artifacts that cannot carry a
manifest.

## Consumer Contract

Downstream packages should read `manifest.json`, choose a target by platform,
architecture, runtime kind (`native` or `web`), and accelerator metadata, then
verify checksums before bundling or loading the files.

Upstream LiteRT-LM's native C ABI remains the default compatibility boundary.
Where upstream source exposes a needed engine but its released C ABI does not,
this repository may add a narrow, independently versioned bridge after runtime
and packaging validation. The LiteRT-LM 0.16+ ASR bridge is the first such
exception; high-level model selection and download policy remain downstream.

New source-built iOS runtimes at the v0.17.0+ compatibility baseline use the
upstream provider-free FST build option. Gemma FST constrained decoding is
unavailable in these candidate artifacts; ordinary inference and generic
function calling remain enabled. Artifact, model, and minimum-OS qualification
is still required before claiming iOS 16.4 compatibility or updating consumers.
See [the precise platform restriction and qualification gates](docs/platform_strategy.md#provider-free-ios-source-build-candidate).

### Hugging Face constrained decoding

Source-built v0.19 runtimes adapt an explicit ByteLevel tokenizer's vocabulary to
lossless grammar bytes, including tokens that split a UTF-8 character. Other
Hugging Face decoder configurations return an unsupported status when creating
constraints. This is separate from the original Qwen model tokenizer repair;
see [the carried fix and qualification limits](docs/upstream_patch_audit.md#100-workaround-tracking-hugging-face-grammar-token-bytes).

JSON-schema constraints in newly source-built v0.19 runtimes allow at most eight
insignificant whitespace characters per JSON gap by default, preventing a model
from using its entire output budget on formatting. Literal string whitespace and
Unicode are unchanged. A top-level `x-guidance.whitespace_pattern` or
`x-guidance.whitespace_flexible` option retains the caller's explicit formatting
policy, including unlimited whitespace; regex and Lark constraints are unchanged.
This bounds formatting, not arbitrary schema size or model completion time.

### Tool-call constraint probe

The planned v0.21.0-3 runtime exposes
`litert_lm_native_tool_constraint_probe_abi_version` (ABI 1) and
`litert_lm_native_probe_tool_call_constraint`. The probe checks whether an
existing engine can compile and instantiate an active constraint for the
supplied tools and tool choice without creating a session or running inference.
Consumers should check both exports and the ABI before calling it and check
the returned status before enabling constrained tool calling.

Pass a nonempty JSON array of function declarations. Each entry is either
`{"type":"function","function":{"name":"..."}}` or a flat `{"name":"..."}`
declaration. Names must be nonempty and unique. A flat declaration cannot
contain the wrapper keys `type` or `function`. Pass NULL for the model default,
or JSON for `"auto"`, `"required"`, a forced function, or an `allowed_tools`
choice with mode `"auto"` or `"required"`. The probe rejects `"none"`.

Status 0 means an active tool-call constraint was created. Unsupported
processors return Unimplemented (12). A successful compilation that yields no
active constraint returns FailedPrecondition (9). Other errors, including
InvalidArgument (3) for malformed inputs, are available through
`litert_lm_get_last_error_message` on the calling thread. The probe checks the
runtime's tool grammar for these inputs. Full JSON Schema support is outside
this contract.

### Bridge callback-copy failures

Probe `stream_proxy_allocation_failure_abi_version()` and require version 1
before relying on lossless callback transport. A missing symbol or unknown
version cannot establish that guarantee; callback ABI version 2 alone does not
provide it. This extension does not enable an otherwise unsupported upstream ABI.

`stream_proxy_has_allocation_failure(callback_data)` returns 1 if copying any
non-NULL text or error failed, otherwise 0. It allocates nothing and records the
failure before forwarding the affected callback. NULL source strings are normal
absence. Successfully copied strings still belong to the consumer and must be
released with `stream_proxy_free_string`; no borrowed fallback strings are sent.

The status is sticky for the proxy's lifetime, including across a later clean
final callback. Use one proxy per turn. Read it after the actual final callback
and after draining queued callbacks, before `stream_proxy_delete`; a non-NULL
argument must be a live proxy, and deletion must not race reads or callbacks.
A NULL proxy returns 1 to fail closed. A failure makes the turn unsuccessful
even when its native finish reason is stop. Callback count, actual final flags,
and native finish reasons remain unchanged; the bridge never synthesizes an
early final callback to report copy failure.

### Bridge finish reasons

When `stream_proxy_finish_reason_abi_version()` returns 1, the final callback
of a `litert_lm_conversation_send_message_stream` turn carries why the turn
ended. Read it with `stream_proxy_get_finish_reason(callback_data)` after that
callback and before `stream_proxy_delete`. A fresh proxy returns 0 until its
final callback; a reused proxy keeps the previous turn's value until then, so
use one proxy per turn or read only after the final callback. If another
message is sent on the same conversation before a turn's final callback, that
turn may report 0.

| Value | Meaning |
| --- | --- |
| 0 | Unknown: not finished, not reported, or an older runtime |
| 1 | Stop token or stop sequence |
| 2 | Output-token budget (`max_output_tokens`) reached |
| 3 | Context window (KV cache) full |
| 4 | Cancelled |
| 5 | Error |

A missing symbol or version 0 means the runtime never reports a cause; treat
it as unknown, never infer truncation from output length. Version 1 requires
the [version-specific finish-reason patch](docs/upstream_patch_audit.md).
Session-API streams always report 0. The patch's
`litert_lm_native_stream_chunk_get_finish_reason` can appear in the runtime's
exported symbols (it does on macOS); it is internal to the bridge, not a
consumer API, and may change without notice.

### Bridge token usage

When `litert_lm_native_usage_abi_version()` returns 1, conversation turns
report exact token counts in a `LiteRtLmNativeUsage`
(`native/bridge/usage_values.h`). Set `struct_size` to
`litert_lm_native_usage_struct_size()` (32) before each read; a getter leaves a
NULL or mismatched struct untouched and returns 0.

- `stream_proxy_get_usage(callback_data, &usage)` reads the usage carried by
  the proxy's final callback. It is set before that callback runs, so read it
  in the callback or after it, before `stream_proxy_delete`. A fresh proxy
  returns 0; a reused proxy keeps the previous turn's usage until the next
  final callback, so never read it while that callback can run.
- `litert_lm_native_conversation_get_last_usage(conversation, &usage)` reads
  the latest `litert_lm_conversation_send_message` or
  `litert_lm_conversation_send_message_stream` turn. Each send resets it, so
  turns on one conversation must not overlap.

Both return 1 with `LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE` set, or 0 with
flags 0 and every count -1. Never treat an unavailable turn as zero tokens.

| Field | Meaning |
| --- | --- |
| `prompt_tokens` | Tokens the turn prefilled: its rendered message, including multimodal tokens, plus, on a conversation's first turn, the start token and any preface not prefilled when the conversation was created. Context kept from earlier turns of the same conversation is not counted. |
| `completion_tokens` | Sampled tokens, excluding a matched end-of-generation sequence of any length and speculative tokens rolled back after a stop or budget. Tokens of a stop sequence the caller applies are included. A natural stop at a cap of N reports N - 1; a cutoff at that cap reports N. |
| `cached_prompt_tokens` | Always -1 in version 1 (`..._CACHED_PROMPT_TOKENS_AVAILABLE` clear). |

A cancelled turn keeps the counts reached before cancellation. A turn is
unavailable when it was cancelled before its prefill completed, ended in an
error, decodes more than one candidate, runs a benchmark decode, or is a
Session API stream. The counts are independent of the finish reason; read both.
Version 1 requires the [version-specific usage patch](docs/upstream_patch_audit.md#91-workaround-tracking-per-turn-token-usage).
