# LiteRT-LM v0.21.0 hardware receipts

The initial tests used [PR #172](https://github.com/leehack/litert-lm-native/pull/172)
at `5ea8c1a6168f87ff1e3c96fe2b52e6f13fa79eee` and upstream
`a38b9962f8f24a65b23d2d870770e43d7da2c8f6`. All tested runtime libraries
report C API `1.2.0`.

The receipts below predate the [ELF symbol isolation change](elf_symbol_visibility.md).
The rebuilt runtime requires its own Android OpenCL, WebGPU and NPU receipts
and the iOS GPU receipt required for stable promotion.
[Local source-build controls](v0210_qualification.md#elf-symbol-isolation-rebuild)

```sh
GH_HOST=github.com git fetch origin pull/172/head
GH_HOST=github.com gh run download 50401770163 -R leehack/litert-lm-native \
  --pattern 'pr-runtime-*' --dir /private/tmp/lane171e-evidence/artifacts
```

[PR Release Qualification run 50401770163](https://github.com/leehack/litert-lm-native/actions/runs/50401770163)

| Model | Bytes | SHA-256 |
| --- | ---: | --- |
| Qwen3-0.6B | 613,722,264 | `c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108` |
| Gemma 4 E2B IT | 2,588,147,712 | `181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c` |
| Qwen3.5-0.8B int8, non-composite export | 963,184,864 | `684d4d34adf7176eb47f6026ff65c33d42584737254e5524a8d1ad62edc21b98` |

## M4 Max

macOS 27.2.1 (`26B131`), arm64. PR artifact `17275314328`,
`libLiteRtLm.dylib` SHA-256
`e7e1491fa7889d3675e4833a2a3ca9865c6006e5c1bc4c4245e3ded19f6d914b`.

```sh
for check in chat usage finish_reason; do
  python3 "tools/litert_lm_${check}_smoke.py" \
    --library "$runtime/libLiteRtLm.dylib" --model "$gemma" --backend "$backend"
done
```

| Runtime layout | Chat | Usage | Finish reason |
| --- | --- | --- | --- |
| Standalone PR dylib, CPU | `4` | exit 0 | exit 0 |
| Standalone PR dylib, GPU | exit 1 | exit 1 | exit 1 |
| Assembled PR candidate, GPU | `4` | exit 0 | exit 0 |

The standalone GPU attempts logged
`Failed to initialize WebGPU environment: INTERNAL: Error creating instance`.
Using the source tag's `prebuilt/macos_arm64/libwebgpu_dawn.dylib` next to the
unchanged PR dylib and setting `DYLD_LIBRARY_PATH` to that directory logged
`Loaded WebGPU Dawn runtime from libwebgpu_dawn.dylib`. The assembled `packaged-qwen-candidates` artifact `17278503813` contains
those exact runtime and Dawn bytes, and all three GPU smokes were repeated
directly against it. Dawn SHA-256 is
`b8d1fe558c84f31b596e67d030abf3d05dd0fa03e608cb50ed4797661b3b56ea`.
The v0.20.2 owner runtime and its own Dawn dylib also returned `4` on this host.

### YNNPACK blocking gate

The upstream auto branch in
[`llm_executor_settings_utils.cc`](https://github.com/google-ai-edge/LiteRT-LM/blob/a38b9962f8f24a65b23d2d870770e43d7da2c8f6/runtime/executor/llm_executor_settings_utils.cc#L348-L370)
requires SDPA and excludes fused SDPA cache update and Gemma. The PR dylib
registered YNNPACK. The tested Qwen3-0.6B fixture produced the following
delegation records at four threads and context 1,024.

| Engine setting on the same PR dylib | Decode | Prefill 128 | XNNPACK cache size |
| --- | --- | --- | ---: |
| Default | `TfLiteXNNPackDelegate` 1,242/1,306 nodes | `TfLiteXNNPackDelegate` 1,293/1,358 nodes | 601,946,856 B |
| Explicit off | `TfLiteXNNPackDelegate` 1,242/1,306 nodes | `TfLiteXNNPackDelegate` 1,293/1,358 nodes | 601,946,856 B |
| Explicit on, activation control | `YNNPackDelegate` 1,868/1,927 nodes | `YNNPackDelegate` 1,959/2,018 nodes | 160 B |

The probe used `litert_lm_engine_settings_set_enable_ynnpack` only for the
explicit arms. All three emitted empty visible text at the 128-token cap for
`Count upward from 1 to 50, separated by commas.` This fixture would compare two XNNPACK paths.

The follow-up screened alternatives on the assembled v0.21.0 runtime. On
macOS, the build must contain YNNPACK and the auto selector must see a
non-Gemma model with `odml.scaled_dot_product_attention` or
`odml.sdpa_transposed` and without `odml.fused_sdpa_cache_update` in the
prefill/decode TFLite graph. The selector reads custom op codes and
StableHLO composite names. Quantization and model-family names alone do not
select YNNPACK. The engine resolves Gemma auto to off, and the executor
keeps iOS auto off.

| Fixture | Decoder delegation under auto | SHA-256 |
| --- | --- | --- |
| Qwen3-0.6B dynamic INT4 with attention composites | YNNPACK 1,921/2,091 nodes | `bf1aba9ce8d963124407353c6aa4cbf72eba78db21ae133de983eac672ce83e0` |
| Qwen3.5-0.8B dynamic INT8 with attention composites | YNNPACK 1,291/1,306 nodes | `63f10ec01fcc6b8fbe36612658593ae99c2b369cada6558f6e18b28ca01824c4` |
| Qwen3-0.6B no-thinking INT4, explicit KV | XNNPACK 1,352/1,415 nodes | `2df6821ec12702dafd33915e7a1a1adc7c4b053f3672fd9555dfaf3a114c4139` |
| Qwen3.5-0.8B non-composite INT8 | XNNPACK 2,065/2,124 nodes | `684d4d34adf7176eb47f6026ff65c33d42584737254e5524a8d1ad62edc21b98` |

The two active bundles contain `odml.sdpa_transposed`. The three
non-active probe fixtures lack both recognized SDPA names. Actual delegation
records determine each result.

[Qwen3-0.6B dynamic INT4 artifact](https://huggingface.co/litert-community/Qwen3-0.6B/blob/8d42ab5f1db14cad987fac57aeb17d070f9e180d/Qwen3-0.6B_dynamic_wi4b32_afp32.litertlm).
[Qwen3.5-0.8B dynamic INT8 artifact](https://huggingface.co/litert-community/Qwen3.5-0.8B/blob/3c9bcc8abb15bb26e89ed2b046b9cc800a606760/Qwen3.5-0.8B_dynamic_wi8_afp32.litertlm).
[Qwen3-0.6B no-thinking INT4 artifact](https://huggingface.co/litert-community/Qwen3-0.6B-int4/blob/01d8620f3233a158edc2aa2c84f5d5e3fa0c02c0/qwen3_0.6b_nothink_q4_block32_ekv1280.litertlm).

The A/B selected the Qwen3-0.6B dynamic INT4 export (343,490,560 bytes).
Auto used the assembled PR macOS runtime. The off arm used the same native
and upstream source revisions and owner carries, built locally with Xcode
27.3 and Bazel 7.6.1. The extra build option was
`--define=litert_enable_ynnpack=false` on the owner
`//bridge:libLiteRtLm.dylib` target with `--jobs=4`. The disabled dylib
SHA-256 was
`a3a785be451f72efd3e73f7f7f60ef4c914940981e7c39ae3cbbb3319e43796d`.

The probe used context 1,024, four CPU threads, seed 1, temperature 0,
top-k 1, disabled thinking and an output cap of 256 tokens. It asked
`List the numbers from 1 through 60 separated by a single space. Output
only the numbers.` One warm-up per arm established separate caches. The
five measured runs per arm used a fresh process each time and alternated
which arm ran first. The C API benchmark reported 33 prefill and 171 decode
tokens per measured turn.

| Trial | Auto prefill tok/s / decode tok/s / send s | Disabled prefill tok/s / decode tok/s / send s |
| --- | ---: | ---: |
| 1 | 213.28 / 166.76 / 1.181 | 114.00 / 81.43 / 2.390 |
| 2 | 210.78 / 157.76 / 1.241 | 116.56 / 81.74 / 2.376 |
| 3 | 209.24 / 156.21 / 1.253 | 109.74 / 63.89 / 2.978 |
| 4 | 219.15 / 162.56 / 1.203 | 119.12 / 81.78 / 2.369 |
| 5 | 218.29 / 165.85 / 1.183 | 118.90 / 83.93 / 2.316 |
| Median | 213.28 / 162.56 / 1.203 | 116.56 / 81.74 / 2.376 |

All ten measured turns returned the space-separated numbers 1 through 60
and finish reason `stop`. Their generated text SHA-256 was
`bb07d88f2280961af684c5760ca5ff9c42d2b7832bcf65a9c0eca3becdf5eab9`.
Every auto log recorded YNNPACK on the decode graph. Every disabled log
recorded XNNPACK and no YNNPACK delegation. Median engine creation took
0.417 s with auto and 0.381 s with the disabled build. The gate passes for
this fixture and workload.

### #161 warm GPU cache

Run two fresh processes with the supplemented PR runtime, the same explicit
cache directory and pinned Qwen3.5-0.8B int8 model. Request `gpu`, set 1,024
context tokens and use greedy sampling (temperature 0, seed 1, cap 512). The
prompt was `Reply with one short sentence saying hello.`.

| Phase | Engine create | Restored | DATA_LOSS | Program cache |
| --- | ---: | ---: | ---: | ---: |
| Cold | 34.84 s | 0 | 0 | 539,669,752 B |
| Warm | 33.15 s | 2 | 10 | 1,069,892,400 B |

Both runs returned byte-identical `Hello! How can I help you today?`.
The warm log includes `Deserialization failed: DATA_LOSS: Deserialization
failed.` and `Initialized InferenceContext from serialized data.`. The
weight cache stayed at 751,917,896 B.

## GCE Linux ext4

`lane171e-ext4`, instance ID `6025356236160528384`, `us-central1-a`,
`e2-standard-4`, Ubuntu 24.04.5 LTS, Linux 7.0.0-1021-gcp, x86_64.
`findmnt -T . -n -o SOURCE,FSTYPE,OPTIONS` reported
`/dev/sda1 ext4 rw,relatime,discard,errors=remount-ro,commit=30` on a
30 GB balanced persistent boot disk. PR artifact `17277111628`
`libLiteRtLm.so` SHA-256
`4369ef346e047b0a81bd32c8dc069b6f1323571e3c12ba9746f0a0cce128d6bd`.

For each trial, create a Qwen3-0.6B CPU engine with four threads, context 1,024
and a separate empty cache directory. Time `litert_lm_engine_delete` with a
monotonic clock immediately after creation. Reload warm, invalidate the first
16 bytes of the exact existing `*.xnnpack_cache` in place, create and delete
again, then reopen the repaired cache. The rebuilt files had the original
601,946,856 byte size and restored the `XNNPACK` header.

| Trial | Cold delete | Warm delete | Stale delete | Repaired delete |
| --- | ---: | ---: | ---: | ---: |
| 1 | 119.24 ms | 161.37 ms | 247.22 ms | 248.97 ms |
| 2 | 277.41 ms | 341.67 ms | 2,398.88 ms | 259.19 ms |
| 3 | 227.47 ms | 295.53 ms | 2,967.42 ms | 139.91 ms |

A separate generate-then-delete series returned byte-identical `\\n\\n4`
in all 12 cases. Its stale deletes were 3,403.70, 69.54 and 78.69 ms. The
generate path gives disk writes extra time before delete, so the immediate
series defines the cold-delete verdict. The immediate series overlapped
model staging on the VM. The separate generate series reproduced the
stale delete stall before that staging.

## Published v0.20.2 controls

The [published owner release](https://github.com/leehack/litert-lm-native/releases/tag/v0.20.2)
records native `8e479bcf8b517e2dfcdbd7d1b10869cfd0d722cd`, upstream
`5a1cfa11ddc9c46c81a9641224ab4204c1ae8f83` and C API `1.1.0`.
The runtime tarballs matched the pinned SHA-256 values and their individual
library bytes matched the release's `SHA256SUMS`.

| Published archive | SHA-256 |
| --- | --- |
| `litert-lm-native-runtime-linux-x64-v0.20.2.tar.gz` | `5f6bb8ed84b9680accf09a018b1103fd386efe72e581f74910e51585003122e7` |
| `litert-lm-native-runtime-macos-arm64-v0.20.2.tar.gz` | `cd54985b97262abfc7fec1561097eb5f43f1dbb6b720522117c404aa0581049a` |

### #116 matched Linux ext4 rerun

The first VM had already been deleted. Both artifacts ran on replacement
instance `lane171e-ext4-ab` (ID `7712307802484009659`) in `us-central1-a`,
matching the `e2-standard-4`, Ubuntu 24.04.5, kernel 7.0.0-1021-gcp and
30 GB `pd-balanced` boot disk. The ext4 mount again reported
`rw,relatime,discard,errors=remount-ro,commit=30`. Both artifacts used the
same Qwen3-0.6B file, four CPU threads and context 1,024. The immediate-delete
protocol above was repeated three times per artifact, with isolated caches
and alternating which artifact ran first. Model staging began after the
timed runs.

| Trial | v0.20.2 cold / warm / stale / repaired (ms) | v0.21.0 cold / warm / stale / repaired (ms) |
| --- | ---: | ---: |
| 1 | 61.82 / 80.11 / 3,654.32 / 79.87 | 85.39 / 104.96 / 3,736.96 / 97.83 |
| 2 | 59.81 / 78.11 / 4,741.11 / 76.64 | 88.01 / 102.62 / 3,739.80 / 100.69 |
| 3 | 63.83 / 77.74 / 3,718.26 / 77.60 | 88.11 / 102.81 / 3,712.54 / 103.40 |

All six stale cases restored the `XNNPACK` header and 601,946,856-byte
cache. The multi-second stall predates v0.21.0. Fresh deletion stayed below
500 ms in all six runs.

### #161 published macOS control

The published macOS dylib SHA-256 is
`621d2abe9088de1766eace53135324abf7656d72073e64ec5fde4c6f3e942aec`.
It used the same Dawn dylib bytes as the candidate. The same M4 Max
(`26B131`), pinned non-composite Qwen3.5-0.8B int8 export, GPU backend,
prompt, token settings and cold/warm protocol were used for all three
pairs, with one clean cache directory per pair.

| Trial | Cold / warm create | Warm restores | Warm DATA_LOSS | Program cache growth |
| --- | ---: | ---: | ---: | ---: |
| 1 | 32.69 / 32.22 s | 2/12 | 10 | 529,805,080 B |
| 2 | 32.69 / 31.96 s | 2/12 | 10 | 529,805,080 B |
| 3 | 32.47 / 31.96 s | 2/12 | 10 | 529,805,080 B |
| v0.21.0 candidate | 34.84 / 33.15 s | 2/12 | 10 | 530,222,648 B |

All six baseline responses were byte-identical to the candidate response.
The baseline program cache grew from 539,205,520 B to 1,069,010,600 B on
each warm attempt. The failure and cache growth predate v0.21.0.

## GCE Windows L4

`lane171e-win-l4`, instance ID `8753255068687954253`, `asia-east1-a`,
`g2-standard-4`, Windows Server 2022 Datacenter build 20348, NVIDIA L4
GRID driver 621.40. PR artifact `17278099309`, `LiteRtLm.dll` SHA-256
`b9e5800aff07e6d19b6e9dc5cc0a9058a8b0dc23d4fda7dea8c43ec4d2295a9f`,
`webgpu_dawn.dll` SHA-256
`8b694074db202ecc19a68a7e683f3d296b6ccdc75130fb42d6e2b03f6588070f`.

Run the public C API chat probe with `gpu`, context 1,024, max output 512,
temperature 0, seed 1, and `What is 2+2? Answer only with the number.`
Use separate processes and the same cache directory for each model's cold
and warm attempts. All four logs show
`Selected adapter: NVIDIA L4, arch=lovelace, vendor=nvidia, backend=Direct3D 12, adapterType=Discrete GPU`.

| Model | Cold create / generate | Warm create / generate | Warm restores | Program cache |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-0.6B | 5.83 / 4.15 s | 1.93 / 2.87 s | 2 | 4,870,600 B |
| Gemma 4 E2B | 9.17 / 4.18 s | 3.23 / 2.82 s | 4 | 12,957,136 B |

All four processes returned `4` after stripping surrounding whitespace
and exited 0. No log contained `Access is denied` or `DATA_LOSS`. Neither
program cache grew on warm reload. Gemma's engine deletes took 4.21 s cold
and 2.20 s warm.

## DDP Android

The arm64 runtime from PR artifact `17275871455` is byte-identical to the
assembled candidate. The SHA-256 digests of `libLiteRtLm.so` and
`libwebgpu_dawn.so` are
`072e825e6b941f2e0bb56c4d510a427f08ce35aed055dece54a2313dafc36816`
and `7282aacdb076ce89f0c9d93107a145b991b99eb1dfbd5b5746dd0d99466ab3c3`.
The latter is the pinned Dawn override.

The GPU probe requested `gpu` in the LiteRT-LM C API with context 1,024,
output cap 1,024, temperature 0, seed 1 and the Windows arithmetic prompt.
Each device ran Qwen3-0.6B and Gemma 4 E2B twice in separate processes with a
model-specific cache. DDP staged both models and runtime libraries in
`/data/local/tmp`. The GPU probe's executable SHA-256 is
`4f63bfeacb313c0685a09623e4fa2ba56dd3eb0fe75d2d59e7e5a63c072a029c`.
All eight pulled responses contained `4` with finish reason `stop`. All
eight processes exited 0 with a hardware OpenCL record for the named device.
The device-side hashes matched both models, the runtime, Dawn and the probe.

| DDP device and firmware | OpenCL GPU | Model | Cold create / generate | Warm create / generate |
| --- | --- | --- | ---: | ---: |
| Pixel 9 Pro `caiman-35`, Android 15 `BP1A.250505.005` | Mali-G715 r0p0 | Qwen3-0.6B | 11.186 / 9.915 s | 1.613 / 10.095 s |
| Pixel 9 Pro `caiman-35` | Mali-G715 r0p0 | Gemma 4 E2B | 21.002 / 0.674 s | 1.562 / 0.551 s |
| Galaxy S24 `e1q-36`, Android 16 `S921U1UES4CYJ1` | Qualcomm Adreno 750 | Qwen3-0.6B | 5.233 / 5.659 s | 4.024 / 5.640 s |
| Galaxy S24 `e1q-36` | Qualcomm Adreno 750 | Gemma 4 E2B | 8.172 / 0.532 s | 4.158 / 0.479 s |

The Tensor G6 probe used
`gemma-4-E2B-it_Google_Tensor_G6.litertlm`, 3,453,960,202 bytes, SHA-256
`d6cbe8d625f4965a8c32565f65ae774d19598d0d967a4c2101a7e04988daaf58`,
and Google Tensor dispatch 2.4.1, SHA-256
`c46a85d4362d77d1ce81eec8d990a2597372a30f874b78b1ad2b2d72d2a4874b`.
Its executable SHA-256 is
`9d088502b27ee813e5de2d84d467be9f4df9fdca0272c02452e116843642ac9e`.
It required `litert_lm_native_npu_preflight_with_settings` to report
`compatible / partition admitted` and checked both
`litert_lm_native_npu_turn_read` and
`litert_lm_native_npu_turn_participating` on a synchronous send. On
Pixel 11 Pro `grizzly-37` (Android 17, build `CD1A.261005.003`, Tensor G6),
the device receipt reports
`NPU preflight status=0 compatibility=1 settlement=1` and
`NPU turn result=1 participating=1`. Engine creation took 0.617 s and
generation 0.108 s. The C response contained `4` with finish reason `stop`.
The device-side SHA-256 digests matched both the owner runtime and dispatch,
as well as the model and probe. Logcat corroborates dispatch activity.

```sh
gcloud --configuration=personal --project=llamadart-cuda-qa-20260916 \
  beta device-run sessions submit android-executable \
  --device="$devices" --executable="$driver" --bucket-name="$bucket" \
  --other-files-to-push="$inputs" --paths-to-pull=/data/local/tmp/lane171e-receipt.log \
  --executable-timeout=25m --flaky-test-attempts=1 --async
```

The first [GPU session](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-d5b37b24-f616-42c7-96f2-270e8a4b7b11/)
and [NPU session](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-8812fa6d-231d-4bce-94c4-15735941fa21/)
passed and exported logcat. The follow-up kept the same binaries and models
and explicitly pulled their stdout for output grading.
[GPU receipts](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-701a5829-dc07-4e4c-81b3-620889babac5/).
[NPU receipts](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-fd31c037-ebbd-4bb3-b1d9-6f51ee98bf15/).

### Galaxy S24 Qwen3 on published v0.21.0-3

The [DDP receipt](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-8c323a48-442d-40b2-a101-a93ccb6c66ba/)
records `e1q-36` (`SM-S921U1`, Android 16 `S921U1UES4CYJ1`, Adreno 750).
The published Android arm64 archive SHA-256 is
`4c19d39846d246237ed86fd4407b283076d444d48d56f5bd66a95203c28a1af2`.
The device verified `libLiteRtLm.so` SHA-256
`f95073851d1e07a90f26f4146585a88e5fab8f5698716f694ff1fed4c45fb9b1`
and `libwebgpu_dawn.so` SHA-256
`7282aacdb076ce89f0c9d93107a145b991b99eb1dfbd5b5746dd0d99466ab3c3`.

- The corrected Qwen3-0.6B bundle (`c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108`)
  selected hardware OpenCL on the Adreno 750, returned `4` with finish
  reason `stop`, and exited 0.
- With `LITERT_DISABLE_OPENCL=1`, LiteRT logged that it disabled OpenCL in
  its GPU environment, but the ML Drift delegate still initialized its
  OpenCL API from serialized data and returned `4`. The setting could not
  force WebGPU on this device. The session is marked FAILED because the
  driver expected this case to be refused.
- The legacy bundle (`555579ff2f4fd13379abe69c1c3ab5200f7338bc92471557f1d6614a6e5ab0b4`)
  also ran with `LITERT_DISABLE_OPENCL=1`. The Android GPU safety guard
  refused it before engine creation with `FAILED_PRECONDITION` (status 9,
  probe exit 1).

To reach WebGPU, a debug app without the `libOpenCL.so` manifest entry ran the
corrected bundle through llamadart `31e4d8e48` on `e1q-36` and `sc-51e-36`
(`SM-S921U1` and `SC-51E`), GPU first and GPU after CPU
([GPU first](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-9a2f5caf-5731-49c7-a448-46198104814b/),
[CPU then GPU](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-2030c6e9-cb1c-454b-95f0-13db6b43f67c/)).

- All four GPU attempts selected the Adreno 750 Vulkan adapter with no OpenCL
  initialization, then refused to create the engine with a catchable error
  that suggests the CPU backend. No text was generated and nothing crashed.
- The log gives the cause: the model needs a 155,582,464-byte buffer and this
  GPU allows 134,217,728 bytes. The error returned to the caller does not
  include it.
- The sessions are marked FAILED because the test rethrows the refusal.
- WebGPU output on this GPU was not checked on v0.21.0-3. Gemma 4 E2B passed
  there on v0.19.1-5.

The published pin includes the WebGPU storage binding limit check for INT8
weights
([LiteRT `89c041f5`](https://github.com/google-ai-edge/LiteRT/commit/89c041f5))
and disables SPIR-V reconvergence mode for Qualcomm Vulkan to avoid the
shader compiler crash
([ml-drift `3629be90`](https://github.com/google-ai-edge/ml-drift/commit/3629be90)).

## DDP iOS XCTest

Ran llamadart's maintained `chat-litert-gpu` XCTest from
`4d5f1affaa0bc75de15c27cd65872ed5f552da3e` on physical iPhone 18 Pro
`iphone18pro-27-2` with DDP Xcode 27.2. The scratch build used the PR
`packaged-qwen-candidates` device and simulator framework slices and the
owner's XCFramework module packaging routine. The signed `tests.zip`
SHA-256 was
`5748515e4e695484dc7a17bb31a137af9b83df8d7afa12e115b16b158beebc28`.
The signed application and PR `LiteRtLm.framework` had equal
`__TEXT,__text` SHA-256
`20f4870f0ba27c7983fb434fdf96a2d4eac379e05c1023a9abe66b8c896dd4ef`.

```sh
dart run tool/testing/validation.dart build --target ios   --profile chat-litert-gpu --model "$qwen" --out "$bundle"
gcloud --configuration=personal --project=llamadart-cuda-qa-20260916   alpha device-run sessions submit xctest --device=iphone18pro-27-2   --xcode-version=27.2 --test="$test_zip" --bucket-name="$bucket"   --other-files-to-push="$model_mapping"   --paths-to-pull=com.example.llamaDartChatExample:/Documents/validation/runs   --xctest-timeout=20m --flaky-test-attempts=1 --async
```

The model SHA-256 verified on-device in 3.19 s. The test's explicit framework
probe logged `LANE171E_LITERT_C_API 1.2.0` and passed. The maintained
generation case then failed at the consumer version check before engine
creation. Results reported 1 PASS, 15 ERROR and 1 NOT_RUN. The model load
error was `LiteRT-LM rejects C API 1.2.0 (version probe status 0)`. That
consumer admitted 1.0.x and 1.1.x. The journal records its v0.20.2 pin and
the dirty scratch build. The signed executable comparison and device-side API
probe establish candidate identity.
[Initial XCTest receipts](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-d80626b2-ef84-4cb9-a426-185e0d8a35a5/).

### Published v0.21.0 rerun

On 2026-12-19, the maintained `chat-litert-gpu` XCTest failed on the physical
iPhone 18 Pro (`iphone18pro-27-2`, iOS 27.2, DDP Xcode 27.2). The signed build
used Flutter 3.47.1, clean llamadart `2685ad91cb890597378d95738d27a36f6848cbc3`
and its pinned v0.21.0 release XCFrameworks. The signed `LiteRtLm.framework`
matched the release's `__TEXT,__text` SHA-256
`20f4870f0ba27c7983fb434fdf96a2d4eac379e05c1023a9abe66b8c896dd4ef`.
The `tests.zip` SHA-256 was
`8f2caf70e7970747ae47738082aaea29510744f0a58f35dcde7deea3ea63096b`.

The device verified the same 613,722,264-byte Qwen3-0.6B model in 3.109 s.
XCTest failed 1/1 test. The journal recorded 1 PASS, 15 ERROR and 1 NOT_RUN.
`C01.load` passed public load and readiness. `C02.unicode` first reached GPU
engine creation, which returned `UNKNOWN (2)` with
`Failed to modify graph with delegate` at `litert_compiled_model.h:2090`.
All 15 errors reported the same engine-creation failure. No generation
completed. [Device Run journal, XCTest XML and system log](https://console.cloud.google.com/storage/browser/ios0210-kiqmopde-llamadart-ddp/automation/sessions/session-68bfafbb-ded6-4ed9-9067-a24e3169517c/).

### Matched GPU baseline and CPU control

**REGRESSION** in GPU engine creation for this profile. Both controls used
the same DDP `iphone18pro-27-2` target, Xcode 27.2 and verified Qwen3-0.6B
bytes as the failing v0.21.0 GPU run. The signed builds used clean llamadart
checkouts, Flutter 3.47.1 and their pinned release XCFrameworks.

| Control | llamadart | Case result | `tests.zip` SHA-256 | Receipts |
| --- | --- | --- | --- | --- |
| v0.20.2 `chat-litert-gpu` | `b2e942456a027fcf0adc3f63618b685e51899663` | 17 PASS, 0 FAIL, 0 ERROR, 0 NOT_RUN | `35fb30413ce4da1b20d524b8fe130a4846958b31d80de2f079fe3d7344943a39` | [DDP GPU baseline](https://console.cloud.google.com/storage/browser/ios0210-wwp9e137-baseline-llamadart-ddp/automation/sessions/session-e771b369-dd5f-4b60-b86b-b0994d82eb41/) |
| v0.21.0 `chat-litert-cpu` | `2685ad91cb890597378d95738d27a36f6848cbc3` | 17 PASS, 0 FAIL, 0 ERROR, 0 NOT_RUN | `aea1c2f83068559a667343f21cb4d367f87e5f4531bd26b0451165ea76588f14` | [DDP CPU control](https://console.cloud.google.com/storage/browser/ios0210-wwp9e137-cpu-llamadart-ddp/automation/sessions/session-5f08afa1-f624-48c3-a570-85e7aea7a747/) |

The baseline passed with explicit GPU selection. The harness leaves iOS GPU
placement unverified. Earlier v0.20.1 GPU functional passes used Qwen3.5 on
iPhone 16 Pro, 17 Pro and SE (3rd generation). [Earlier llamadart device evidence](https://github.com/leehack/llamadart/blob/2685ad91cb890597378d95738d27a36f6848cbc3/website/docs/platforms/known-platform-issues.md#L38-L51).

Upstream v0.21.0 lists GPU memory and initialization changes. The older iOS
delegate failure in #4055 used a different dynamic INT4 export and was
reported fixed in v0.19.0.
[v0.21.0 release notes](https://github.com/google-ai-edge/LiteRT-LM/releases/tag/v0.21.0), [upstream #4055](https://github.com/google-ai-edge/LiteRT-LM/issues/4055).

### Apple10 fp16 weights-description fix

Device Run ran `chat-litert-gpu` with the same Qwen3-0.6B model and fp16.
The published v0.21.0 binary fails during GPU engine creation on iPhone 17 Pro
and iPhone 18 Pro. The local source build carries
[ML Drift `f28d46ad`](https://github.com/google-ai-edge/ml-drift/commit/f28d46ad9b68abaac3bfed4698d2ffed26d8a129).

| Runtime | Device | Cases | Decode tok/s | Prefill tok/s | Device Run session |
| --- | --- | --- | --- | --- | --- |
| Published v0.21.0 | iPhone 17 Pro, iOS 26.5 | 1 pass, 15 errors, 1 not run | — | — | `db18de07-b332-4bb1-8b63-5cbe25c599b8` |
| Published v0.21.0 | iPhone 18 Pro, iOS 27.2 | 1 pass, 15 errors, 1 not run | — | — | `68bfafbb-ded6-4ed9-9067-a24e3169517c` |
| Local build with fix | iPhone 18 Pro, iOS 27.2 | 17/17 pass | 50.07–50.10 | 259.6–260.8 | `99dc6910-f1a7-40da-a571-5217766774e3` |
| Local build with fix | iPhone 17 Pro, iOS 26.5 | 17/17 pass | 32.87–32.89 | 180.7–182.2 | `f411d0ad-6d43-41b9-ad2a-b28643af2ede` |
| Local build with fix | iPhone 16 Pro, iOS 18.3 | 17/17 pass | 24.33–24.39 | 80.9–81.0 | `b83cc110-c0a1-4bc2-b780-6ce80d5a4756` |
| v0.20.2 baseline | iPhone 18 Pro, iOS 27.2 | 17/17 pass | 46.31 median | 201.20 median | `e771b369-dd5f-4b60-b86b-b0994d82eb41` |

The iOS case totals measure functional assertions. The test harness does not
verify iOS GPU placement.

The macOS arm64 GPU chat smoke with the local fix returned `{"answer": "4"}`.
A local Xcode 27.3 build also passed without the patch, so the release gate
used the CI-built candidate. [Qualification issue #175](https://github.com/leehack/litert-lm-native/issues/175).

### CI-built v0.21.0-1 GPU qualification

The candidate came from [preparation run 50511957259, attempt 2](https://github.com/leehack/litert-lm-native/actions/runs/50511957259/attempts/2),
artifact `17329030132`, at native commit
`872f8e2afef98a57da43ee4e78d2a77da840abea`. The signed XCTest from
llamadart `5e643e9bb3983ad064d6d901526f42e25ddc213f` restored C API 1.2
admission and used the candidate frameworks in a scratch worktree. The
signed `LiteRtLm.framework` UUID and `__TEXT,__text` SHA-256 matched the
candidate. The executable section SHA-256 was
`78f6ed5fd2fec076ae94cd89baa492f2337c602544d7f4a81db9df1068eb4362`.
The `tests.zip` SHA-256 was
`f3b31071004d262753cc4c40f725e403f4a44c81e656abd7ffc56db0ed16f769`.

Each physical Device Run target passed XCTest and all 17 `chat-litert-gpu`
cases with generation, the verified Qwen3-0.6B model, and the default fp16
text decoder. Rates are the median of three benchmark turns after warmup.
The journal records explicit GPU selection and the runtime activation default.
The harness grades functional assertions on iOS. The optional Mac Catalyst
constructor probe was skipped.

| Device Run target | Cases | Decode tok/s | Prefill tok/s | Receipt |
| --- | --- | ---: | ---: | --- |
| `iphone18pro-27-2` | 17/17 | 49.88 | 259.37 | [Device Run](https://console.cloud.google.com/storage/browser/rel0211-50511957259-llamadart-ddp/automation/sessions/session-1fb2e549-75e1-4ce7-8c31-0cb07f64ccce/) |
| `iphone17pro-26-5` | 17/17 | 32.75 | 179.34 | [Device Run](https://console.cloud.google.com/storage/browser/rel0211-50511957259-llamadart-ddp/automation/sessions/session-2918d091-6bb1-48df-b786-ac3a1e89ec58/) |
| `iphone16pro-18-3` | 17/17 | 24.11 | 81.97 | [Device Run](https://console.cloud.google.com/storage/browser/rel0211-50511957259-llamadart-ddp/automation/sessions/session-9c188e30-4b18-40d3-827f-abfecfba635b/) |

The macOS arm64 candidate GPU smoke returned `{"answer": "4"}` on Apple M4
Max using the same model. The loaded runtime SHA-256 was
`4be9768959d8103132b0547c688f6d1981361ac327ff569606ab27c045686256`.
The two staged Device Run input generations were deleted and the results
retained.

[Publication run 50536566853](https://github.com/leehack/litert-lm-native/actions/runs/50536566853)
promoted the same candidate. Readback verified all 17 release assets, 58
records across 15 carry IDs, and manifest SHA-256
`b51d83765273f23c0beb53649f0f94bebba1f7fab2086cb3a02c70816158f4c7`.
[Published v0.21.0-1](https://github.com/leehack/litert-lm-native/releases/tag/v0.21.0-1).

## Teardown

The two GCE instances were deleted with `--delete-disks=all` and the temporary
`lane171e-ssh` firewall rule was deleted. Follow-up inventory returned zero
`lane171e-` instances, disks, firewall rules and addresses. All 13 staged
DDP input generations were deleted and neither input prefix listed any
remaining objects. DDP execution receipts are in the project results bucket.

The follow-up removed the replacement ext4 VM and boot disk and deleted
`lane171e-ab-ssh`. The project inventory again found no lane instances,
disks, firewall rules or addresses. The iOS `tests.zip` and model generations
were deleted. Device Run reached a terminal result and retained the receipts.
The published v0.21.0 rerun and both controls removed their staged input
generations and retained their Device Run receipts.

## v0.21.0-5 device qualification

[Preparation run 53201875324, attempt 1](https://github.com/leehack/litert-lm-native/actions/runs/53201875324/attempts/1)
built native commit `18c61be758daacf72b0b8d327e13f0e5fc4d0f2e` against
LiteRT-LM v0.21.0 at `a38b9962f8f24a65b23d2d870770e43d7da2c8f6`.
The downloaded ZIP matched artifact `18431183350`. The manifest recorded
passing CPU model smokes on Linux x64, macOS arm64 and Windows x64.

| Prepared file | SHA-256 |
| --- | --- |
| Candidate artifact ZIP | `88e7919580cffa54c5d9904e225980fb94649f690b2738f43c35c9cf37762753` |
| `manifest.json` | `69698fddbce634bf4814107844a8c568271859c7df0a49292a9e44842f7d8a1f` |
| Android arm64 archive | `b6e27ae845178ac81cbbae5072ce93267a3d3dbcd5ff5a128c879d8f1648f608` |
| iOS arm64 archive | `67afbe60123b706595401dd396df804a46da1ce316a2f1c32bc147075ddb89d0` |

### Galaxy S24

Firebase Test Lab used a physical SM-S921U1 (`e1q`, API 36, build
`S921U1UES4CYJ1`) with Adreno 750. The C API probe hashed the installed
libraries and model on the device. The v0.21.0-5 runtime SHA-256 was
`2b1a7ebd6bb27261eaf1c38f4469368b4f9bd14b2332ff90e31c451a9962521f`.
The APK for the WebGPU cases omitted the Android `libOpenCL.so` declaration.
The default-log run confirmed the Adreno 750 Vulkan adapter.

| Check | Result | Firebase Test Lab matrix |
| --- | --- | --- |
| Qwen3-0.6B WebGPU, default logging | Engine creation returned `RESOURCE_EXHAUSTED (8)`. The public message reported 155,582,464 bytes required and 134,217,728 bytes allowed, with no private transport marker. | [matrix-33q7uh1o091a5](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/9000507078076023943) |
| Qwen3-0.6B WebGPU, silent logging | Engine creation returned the same status and byte-for-byte identical public message. The delegate error line was suppressed. | [matrix-34gvq8au257of](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/6355636516671183727) |
| OpenCL and CPU controls | Qwen3-0.6B on OpenCL and SmolLM2-135M on OpenCL and CPU generated byte-identical text to published v0.21.0-4. | [matrix-lbe64txpdq5na](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/6455975495605351173) |
| Qwen3-ASR-0.6B WebGPU | ASR engine creation returned `RESOURCE_EXHAUSTED (8)` with the same required and allowed byte counts as the delegate log, with no private transport marker. | [matrix-3hef12os9s674](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/5036130073902338438) |

Published v0.21.0-4 supplied the [control transcripts](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/8113546167728178278). The same ASR fixture exceeded the same limits on v0.21.0-4 and
the public bridge returned `INTERNAL (9)` with a generic graph error.
[matrix-28a9zyi6qh7dj](https://console.firebase.google.com/project/llamadart-device-qa-20260916/testlab/histories/bh.64fd75b2914b4356/matrices/5625134748135835527).

The OpenCL log confirmed the Adreno 750 GPU for both GPU controls. The CPU
control selected `cpu` explicitly. The probe used a 1,024-token context,
temperature 0, top-k 1, seed 1 and a 64-token output limit. Model SHA-256
values were `c5f39b4191926786c3e6668b62af4d6eb15248dfc7a5348252a9b406f33f2108`
for corrected Qwen3-0.6B, `ccdc5c85735743f081b7d44ca309cab569f76c0f2f0e8e163449a63721969c37`
for SmolLM2-135M, and `d4444d51f0c08142f57e16097673150f3ea02900a00b29a58a41f6e7578db251`
for Qwen3-ASR-0.6B. No suitable model was found that reaches this limit in a
vision or audio executor compiled at session creation.

### iPhone 18 Pro

Physical Device Run target `iphone18pro-27-2` passed XCTest and all 17
functional `chat-litert-gpu` cases with Xcode 27.2. The signed bundle came
from the scratch llamadart commit `39f1a5d241d84435de1b5701c1e4c2d254e820c8`.
The Mach-O UUIDs and `__TEXT,__text` digests for both LiteRT frameworks
matched the prepared iOS arm64 archive and XCFrameworks. The signed
`tests.zip` SHA-256 was
`2c4e4193129c87546344d412d8ace110acbd0f6bfaa2cb1245153b5bb874245f`.
The promotion receipt binds the 17/17 result to the manifest and iOS
arm64 archive digests above.
[Device Run session](https://console.cloud.google.com/storage/browser/llamadart-cuda-qa-20260916-devicerun/automation/sessions/session-b6f766d4-87c6-43d1-9e86-b10861bbcc1b/).

### Device time and teardown

All eight Android matrices reached a terminal state. The four candidate
matrices used 49 test seconds, and the candidate and baseline together
used 100 test seconds across eight rounded Test Lab minutes. The iPhone
session reported 80 billable device seconds. The combined gross estimate
at the published rates was US$0.78 before quotas or credits. The staged
Android model inputs and the staged iOS model and tests archive were
removed after collection. The provider results were retained.
