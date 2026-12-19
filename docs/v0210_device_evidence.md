# LiteRT-LM v0.21.0 hardware receipts

The tests used [PR #172](https://github.com/leehack/litert-lm-native/pull/172)
at `5ea8c1a6168f87ff1e3c96fe2b52e6f13fa79eee` and upstream
`a38b9962f8f24a65b23d2d870e43d7da2c8f6`. All tested runtime libraries
report C API `1.2.0`.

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
`Count upward from 1 to 50, separated by commas.` With this fixture, the
requested `--define=litert_enable_ynnpack=false` build would compare two
XNNPACK paths. The build and determinism/throughput gate remain pending a
fixture with observed YNNPACK delegation under auto. The disable define is the
fallback if that qualified comparison shows a regression.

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

## Teardown

The two GCE instances were deleted with `--delete-disks=all` and the temporary
`lane171e-ssh` firewall rule was deleted. Follow-up inventory returned zero
`lane171e-` instances, disks, firewall rules and addresses. All 13 staged
DDP input generations were deleted and neither input prefix listed any
remaining objects. DDP execution receipts are in the project results bucket.
