# Android NPU placement ABI v1

Probe for all seven exports in [the C header](../native/bridge/npu_placement.h)
and require `litert_lm_native_npu_abi_version() == 1`. Earlier binaries,
including the published v0.20.0, have no placement signal. Existing upstream
CPU and GPU entry points keep their original ABI.

1. Call `litert_lm_native_npu_preflight` with NPU engine settings, the
   actual model, and the dispatch directory visible to the application. This
   operation creates the engine once. Check the upstream status **and** the
   separate compatibility and settlement outputs. Release any returned engine
   with `litert_lm_engine_delete`, including an engine that fell back.
2. Create a conversation on that engine. Allocate a fresh turn with
   `litert_lm_native_npu_turn_create` and check for NULL. Pass the turn to
   `litert_lm_native_npu_send` or `litert_lm_native_npu_send_stream`.
   The message, options, callback and response follow the upstream conversation
   ABI. A second send on the handle returns invalid argument.
3. Check send status and read `litert_lm_native_npu_turn_read` after synchronous
   completion or from the final streaming callback. Release the handle with
   `litert_lm_native_npu_turn_delete(&turn)`. The scalar result can be copied.
   The handle can outlive the engine. Deletion clears the caller's pointer;
   callers must serialize handle access with deletion and discard other aliases.

| Output | Wire values |
| --- | --- |
| Compatibility | 0 unavailable, 1 compatible, 2 unsupported vendor protocol, 3 incompatible model or vendor environment, 4 unknown |
| Engine settlement | 0 unknown, 1 primary graph has an NPU delegate partition, 2 primary graph resolved without an NPU partition |
| Turn result | 0 unknown (no qualifying completion), 1 some NPU work completed, 2 observed CPU fallback, 3 pending, 4 send failed or cancelled, 5 handle released or NULL |

Preflight inspects the primary text decoder's compiled execution plan. A cached
vendor table for a different requested dispatch path makes the pairing
incompatible. Compatibility uses the runtime's vendor negotiation and model
compilation. It has no Tensor generation or Qualcomm model-name whitelist.
On other platforms preflight reports unavailable and returns the upstream
unimplemented status.

A positive turn requires a successful synchronous vendor invoke inside the
primary model's prefill or decode for that send and successful turn completion.
The result allows partial NPU placement. CPU partition coverage remains unknown.
CPU fallback requires a completed primary invocation whose active execution
plans contain only recognized CPU kernels. An unrecognized kernel, an async
submission alone, and activity in an auxiliary graph yield no placement proof.
A device support claim requires exercising that vendor, model and runtime on
hardware.

## Optional turn progress ABI v1

With placement ABI 1 available, probe for both
`litert_lm_native_npu_turn_progress_abi_version` and
`litert_lm_native_npu_turn_participating`. Use the progress read only when the
version returns 1. With a missing export or another version, use the terminal
placement result alone.

Read `litert_lm_native_npu_turn_participating(turn)` from a data callback to
learn whether the turn has already completed a qualifying synchronous vendor
invoke. The atomic read returns 1 as soon as this happens and remains 1 for the
life of the handle, even if the turn later fails or is cancelled. It returns 0
for NULL, a fresh handle, or a turn with no qualifying dispatch, including a
CPU-only turn. Serialize the read with handle deletion.

Continue to check the terminal result from `litert_lm_native_npu_turn_read`.
Placement ABI 1 still reports `pending` during data callbacks and settles
before the final callback.

## Optional resolved NPU settings ABI v1

Probe for `litert_lm_native_npu_resolved_settings_abi_version`,
`litert_lm_native_npu_resolved_settings_struct_size` and
`litert_lm_native_npu_preflight_with_settings`. Use them only when the version
returns 1 and the size returns 32. The struct and bit values are in
[`npu_resolved_settings_values.h`](../native/bridge/npu_resolved_settings_values.h).

`litert_lm_native_npu_preflight_with_settings` behaves like
`litert_lm_native_npu_preflight` and also reports how the executor resolved
its handwritten NPU options ([#136](https://github.com/leehack/litert-lm-native/issues/136)).
Set `struct_size` to 32 first. A NULL report or another size returns invalid
argument and leaves the report untouched. Otherwise every field is rewritten,
including when engine creation fails after resolution; `flags` 0 means nothing
was resolved. Other platforms return unimplemented with `flags` 0.

| Field | Meaning |
| --- | --- |
| `flags` | Bit 0 available; 1 generic compiler-plugin path (no `TF_LITE_AUX`, handwritten options do not apply); 2 the model has executor metadata; 3 it has `LlmNpuExecutorMetadata`; 4 ringbuffer KV cache; 5 the ringbuffer forced handwritten cache updates the options did not request |
| `metadata_present_mask`, `metadata_value_mask` | Options `LlmNpuExecutorMetadata` sets, and their values |
| `explicit_override_mask`, `explicit_value_mask` | Options the engine settings set; these take precedence over metadata |
| `resolved_mask` | Options the executor uses; unset options resolve to false |

Option bits: 0 NEON greedy sampling, 1 handwritten masking, 2 handwritten KV
cache update, 3 handwritten per-layer embeddings, 4 non-greedy sampling.

The runtime keeps upstream defaults and logs a warning when a model has no
`LlmNpuExecutorMetadata`. Resolved settings describe executor configuration,
not hardware placement; use the placement results above for that.

## v0.20.1-5 hardware qualification

The shipped Android arm64 runtime passed direct C ABI placement and turn
progress checks with LiteRT NPU dispatch 2.4.1 on these device and bundle pairs.
The runs verified NPU participation. CPU partition coverage remains unknown.

| Device | SoC | Passing bundle |
| --- | --- | --- |
| Pixel 11 Pro | Tensor G6 | Gemma 4 E2B G6 |
| Pixel 10 | Tensor G5 | Gemma 3 1B q8 G5 |
| Galaxy S23 | Snapdragon SM8550 | Gemma 3 1B q4 sm8550 |
| Galaxy S24 | Snapdragon SM8650 | Gemma 3 1B q4 sm8650 |
| Galaxy S25 | Snapdragon SM8750 | Gemma 3 1B q4 sm8750 |
| Galaxy S26 | Snapdragon SM8850 | Gemma 3 1B q4 sm8850 |
| Galaxy Tab S10+ | MediaTek Dimensity 9300+ (MT6989) | Gemma 3 1B q4 mt6989 |

Qualcomm dispatch 2.4.1 requires QAIRT 2.52.0
(`com.qualcomm.qti:qnn-runtime:2.52.0`). The dispatch requires QnnSystem API
1.16 or newer. QAIRT 2.47.0 provides 1.11 and failed engine creation on the
Galaxy S24.
