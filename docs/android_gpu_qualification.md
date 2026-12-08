# Android GPU qualification

The v0.17.0 native wrapper must retain the Android Dawn correction in
`tools/prebuilt_overrides.py`. Do not remove this compatibility override merely
because the upstream version advances; repeat the affected device/model rows.

## Controlled Pixel comparison

On 2026-09-16, a Pixel 9 Pro (Mali-G715, Android 17/API 37) ran the maintained
llamadart engine and chat-feature smokes through a temporary Flutter application
(target SDK 36). GPU was explicitly requested and native logs selected Vulkan.

| Runtime | Qwen3 0.6B GPU | Gemma 4 E2B GPU |
| --- | --- | --- |
| v0.16.0-native.2 baseline | PASS | PASS |
| Published v0.17.0-2 | Vulkan device loss/readback failure | Vulkan device loss/readback failure |
| v0.17.0-2 with only the pinned Dawn replacement | PASS | PASS |

The candidate APK changed exactly one non-signature entry:
`lib/arm64-v8a/libwebgpu_dawn.so`. Its SHA256 is
`7282aacdb076ce89f0c9d93107a145b991b99eb1dfbd5b5746dd0d99466ab3c3`,
from upstream commit `f73637c57f0940b53da184e0d5adfc52a4e55eef`.
The corrected production packager independently downloaded matching bytes.
All other runtime libraries and application payload entries were unchanged.
This isolates a sufficient packaging repair; it does not identify an upstream
Dawn source-level defect.

Qwen3 exercised tokenization, detokenization and 32-token generation with a
1024-token context. It emitted nonempty thinking within that bounded budget.
Gemma exercised plain chat, thinking, tool calls and native tool history.
These are functional checks, not accuracy or performance benchmarks. The first
Qwen3 candidate initialization took about 147 seconds; cached and cold timings
must not be compared as a performance claim.

Model SHA256 identities:

- Qwen3 0.6B: `555579ff2f4fd13379abe69c1c3ab5200f7338bc92471557f1d6614a6e5ab0b4`
- Gemma 4 E2B: `181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c`

## Scope and remaining qualification

The Vulkan comparison intentionally omits optional vendor OpenCL library
visibility declarations in every arm. Adding those declarations to the new
runtime selects OpenCL but produced a separate native crash; this is not an
OpenCL qualification or recommendation to remove application declarations.

Qwen3.5 0.8B int8 GPU allocation failures reproduced on both original runtimes;
the Dawn correction does not establish support for that workload. Gemma's
Metal shader binding failure on the iOS simulator also reproduced on both
original runtimes and is outside this Android change. CPU rows passed before
this repair. Other Android GPUs and Android x64 remain untested on hardware.

Apply the correction through the owner packaging workflow, publish a new
immutable wrapper version, then qualify its exact packaged artifact before
updating downstream pins. The local single-library candidate does not qualify
a future release or authorize consumer PR #503 to merge unchanged.

## WebGPU sampler (v0.19.0 through v0.19.1-4)

Android runtimes `v0.19.0` through `v0.19.1-4` define the OpenCL sampler
functions but not the WebGPU ones. On a device or app without loadable OpenCL,
the linked accelerator selects WebGPU, the engine loads, and the first
`SampleLogits` returns `Can not find OpenCL library on this device` because the
OpenCL sampler is the only one linked and does not report itself unavailable
(Galaxy S24, Gemma 4 E2B,
[litert-lm-native#120](https://github.com/leehack/litert-lm-native/issues/120)).
Later runtimes link both samplers and the build rejects a candidate missing
either. Device result on the fixed runtime: pending.

## GPU environment teardown patch

LiteRT `9fe5be45`, pinned by LiteRT-LM 0.17.x, loads OpenCL before it records
the GPU environment options. When OpenCL cannot be loaded, as in an Android app
that does not declare `libOpenCL.so`, the WebGPU delegate's destroy callback is
never recorded, so deleting an engine never destroys its Dawn device and the
driver keeps the engine's graphics memory.
`native/bridge/litert_gpu_environment_destroy_callback.patch` applies the
ordering of LiteRT `9c8ae4e0fc` to the source-built runtime.

Only the Android libraries change. Upstream's `linux` and `windows` Bazel
configurations define `LITERT_DISABLE_OPENCL_SUPPORT`, and Apple builds default
to no OpenCL support, so the early return is not compiled there and the patch
moves a statement between two points with nothing in between.

`tools/build_upstream_runtime.py` selects the patch by the `LITERT_REF` pinned in
the upstream `WORKSPACE`. The listed commits are the ones the patch has been
matched against (LiteRT-LM v0.15.0, v0.16.x, v0.17.x and one development pin
share the same `gpu_environment.cc`); the list is not the proof. Every Android
build then disassembles `GpuEnvironment::Initialize` in the built library with
the NDK's `llvm-objdump` and fails unless the call that records the options
precedes the OpenCL setup, so an unlisted pin with the old ordering, a patch
that silently stops taking effect, or a build without the function cannot
produce an artifact. The same check runs on any library:

```sh
python3 tools/gpu_environment_teardown.py path/to/libLiteRtLm.so
```

A later pin that already contains the reordering builds without the patch and
passes the check. Remove the patch and its list entries once no supported
upstream line pins a listed commit.

Galaxy S24 (`SC-51E`, Android 16, Adreno 750), Qwen3 0.6B on WebGPU/Vulkan,
engine create, 32-token generation and delete in one process, measured with
`dumpsys meminfo` on 2026-10-06. The two runs used different physical devices
of the same model and build:

| Runtime | Sequence | Graphics before / engine alive / after delete | Outcome |
| --- | --- | --- | --- |
| Published `v0.17.0-7` | four CPU engines, then GPU engines | 55 / 2058 / 2058 MB | Killed by lmkd during the second GPU engine |
| `v0.17.0-7` with only `libLiteRtLm.so` rebuilt with the patch | four GPU engines | 55 / 2017 to 2058 / 55 MB | Passed, no growth |

The published runtime never logs `Destroyed WebGPU delegate environment.`; the
patched one logs it once per delete. The patched library was a local
android-arm64 build with NDK r28c, not a packaged release artifact; release
builds use r28b. Other Android GPUs and Android x64 are untested on hardware.


## v0.18 candidate qualification (2026-10-07)

Candidate owner head `f9819d3b89cdd765d414f193986696cba20a2a50` builds
LiteRT-LM `b2f686e2ed4718fb84ec398a61dd59ca0f0aff27` / LiteRT
`26895c9fbcc25c43faa8c1a98cd1fd28951602c3`. Physical Firebase Test Lab
execution used the maintained public Dart API, Flutter 3.47.1, context 1024,
32 generated tokens, and the exact Qwen/Gemma hashes above. The test consumer
has isolated harness changes; its dirty-source report is supplemented by exact
native-library and patch provenance, not treated as a clean production build.
The generic validator reports `qualified=false` because its structured
accelerator/provenance fields are incomplete; native adapter/delegate logs and
library hashes provide supplemental evidence for the specific rows below.

| Device / model | Stock v0.18 | Only Dawn replaced with the pinned historical binary |
| --- | --- | --- |
| Pixel 9 Pro, API 35, Mali-G715 / Qwen3 0.6B | Raw GPU inference times out after Vulkan `VK_ERROR_DEVICE_LOST` | Raw GPU inference passes |
| Galaxy S24, API 36, Adreno 750 / Qwen3 0.6B | Engine creation rejects a 155582464-byte buffer against a 134217728-byte storage binding limit | Same allocation failure; Dawn replacement is insufficient |

In the controlled comparison, non-signature APK entries compare byte-for-byte; only `lib/arm64-v8a/libwebgpu_dawn.so`
changes, to SHA256
`7282aacdb076ce89f0c9d93107a145b991b99eb1dfbd5b5746dd0d99466ab3c3`.
The original API 37 Pixel row is unavailable in the current device catalog;
API 35 is supplemental device-family evidence.

The consumer's existing Qwen template separately fails v0.18 native chat:
upstream now normalizes content to arrays, while the override concatenates
strings. This is not a GPU driver failure. A consumer template adjustment must
preserve string and text-part-array prompts, real `tool_response` payloads,
thinking, history and explicit rejection of unsupported content. Changing only
the message wire representation is insufficient because v0.18 normalizes it.
The final combined Pixel Qwen run passed all 17
selected cases, including three reloads, using the tool-safe template adjustment
and the pinned Dawn replacement. A second run also
passed all 17 cases and observed final disposal for 15 seconds: graphics memory
fell from about 2344 MiB to 61 MiB and remained there for five samples.
Peak graphics memory was about 2392 MiB. Exact library hashes and the isolated
consumer patch remain part of the qualification evidence. Do not move consumer pins until the
consumer adjustment is carried by a reviewed change.

Pixel Gemma 4 E2B also passed all 17 selected public-API cases with the
pinned Dawn replacement, including cancellation, three reloads and recovery.
Post-disposal graphics memory returned from about 2049 MiB to 61 MiB and
remained there for five samples; peak graphics memory was about 2083 MiB.
The initial Android Gemma attempts failed during model download or isolated
test-harness preparation before inference. The passing run used privately
staged, SHA256-verified weights and a single initialized instrumentation
automation connection shared by staging and the memory sampler.

Physical iPhone 16 Pro / iOS 18.3 candidate Metal tests passed Qwen (with the
consumer template adjustment) and Gemma: all 17 selected public-API cases,
including cancellation, three reloads and recovery, with native Metal
initialization and five environment destruction events. This proves the retained
framework-path/provider-free bundle works; it does not prove the patch can be
removed. iOS 16.6 produced only Firebase infrastructure errors, and iOS 16.4 is
unavailable. Neither row is a minimum-OS pass.

The new bridge also built against real upstream v0.17.0
`e9fd8c53ff968071774206163027dd84bedfe925` on Ubuntu 24.04 / Linux x64;
the Moonshine/JFK ASR smoke transcribed the audio and emitted one final event.
The published v0.17.0-8 S24 control also logs
the same 128 MiB binding validation error, although it proceeds through engine
creation and most generation/lifecycle cases. Three text assertions fail. Thus
the limit error is preexisting; v0.18 additionally fails delegate initialization.
Do not classify the entire device/model failure as a new v0.18 regression or
claim that the old runtime is qualified on this S24 row. Adapter-supported and
requested/device limits still need comparison before changing limit policy.

The S24 failure is tracked in [issue #51](https://github.com/leehack/litert-lm-native/issues/51).
It remains an unsupported device/model row; keep the runtime failure explicit
and do not call the v0.17 control a pass. Missing minimum-iOS execution evidence
remains a qualification limit. Hosted CPU checks do not close these gaps.

## Qwen3.5 0.8B int8 on Pixel 9 Pro (v0.20.1-3)

On 2026-11-08 a Pixel 9 Pro (`caiman-35`, API 35, Mali-G715) aborted the app
while creating a GPU engine for `Qwen3.5-0.8B_int8.litertlm` on v0.20.1-2
(OpenCL; [#152](https://github.com/leehack/litert-lm-native/issues/152),
[llamadart#2946](https://github.com/leehack/llamadart/issues/2946)).
The model's GPU graph compiles into 12 ML Drift inference contexts, 10 of
them with 22,698 to 37,029 GPU nodes. Each context leaves roughly 230 MB of
small host heap objects; Scudo exhausts its primary regions while the 9th
context is built and aborts with `internal map failure (error desc=Out of
memory)`. An abort cannot be caught by the caller. The Galaxy S24 (Adreno 750)
creates the same model, and the Pixel 9 Pro has more RAM than the S24, so the
failure is not total device memory. The v0.17 Vulkan route ran out of memory on
the same device, so the defect is not tied to one runtime generation.

The preflight refuses the exact model before initialization when the single
Vulkan device reports vendor `0x13B5` and device `0xB8A20000`, whatever the
driver version, with `FAILED_PRECONDITION` and the message prefix
`Android GPU safety restriction`. Incomplete or ambiguous Vulkan probes do not
deny it: the model runs on Adreno 750, unlike the Qwen3 rule, which denies when
it cannot establish the GPU.

| Model | SHA-256 | Size (bytes) |
| --- | --- | --- |
| Qwen3.5 0.8B int8 | `684d4d34adf7176eb47f6026ff65c33d42584737254e5524a8d1ad62edc21b98` | 963184864 |

The rule is wider than a driver pin because the heap footprint belongs to the
graph, not to one driver build. Remove it once an upstream ML Drift release
bounds per-context host memory and a Pixel 9 Pro run completes engine creation.

## OpenCL device record (v0.20.1-1)

`v0.20.x` Android runtimes use OpenCL whenever the device has a GPU-type
OpenCL device, and LiteRT logs only `Created default OpenCL device.` about it.
The `litert-opencl-device-record` carry
(`native/bridge/litert_opencl_device_record_v0201.patch`, [#148](https://github.com/leehack/litert-lm-native/issues/148))
adds one info record, once per `GpuEnvironment` OpenCL device creation, under
logcat tag `litert`:

```
OpenCL device: name=<CL_DEVICE_NAME>, vendor=<CL_DEVICE_VENDOR>, type=<GPU|CPU|ACCELERATOR|CUSTOM|OTHER>
```

The device is the one LiteRT created, so the record names the hardware the
delegate runs on; it is not per-request execution proof. The record is Android
only (`LITERT_HAS_OPENCL_SUPPORT`), and `build_upstream_runtime.py` fails an
Android `v0.20.1` build whose `libLiteRtLm.so` lacks the format string.
Consumers must treat `type` other than `GPU` and software or CPU names as
non-hardware.

Device check (2026-12-06, DDP, `chat-litert-gpu` from llamadart `f5a1b394` with the
CI-built `libLiteRtLm.so` of this carry swapped into the otherwise published
`v0.20.1` APK, staged Qwen3-0.6B): both sessions passed, logcat tag `litert`,
one record per engine load (three loads each), immediately after
`Created OpenCL device from provided device id and platform id.`

| Device | Record |
| --- | --- |
| Pixel 9 Pro (`caiman-35`) | `OpenCL device: name=Mali-G715 r0p0, vendor=ARM, type=GPU` |
| Galaxy S24 (`e1q-36`) | `OpenCL device: name=QUALCOMM Adreno(TM) 750, vendor=QUALCOMM, type=GPU` |

`CL_DEVICE_NAME` is logged as the driver reports it, so Mali names carry a
revision suffix.
