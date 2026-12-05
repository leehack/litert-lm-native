#ifndef LITERT_LM_NATIVE_NPU_PLACEMENT_H_
#define LITERT_LM_NATIVE_NPU_PLACEMENT_H_

#include "bridge/litert_lm_bridge.h"
#include "bridge/npu_placement_values.h"
#include "bridge/npu_resolved_settings_values.h"
#include "c/conversation.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct LiteRtLmNativeNpuTurn LiteRtLmNativeNpuTurn;

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_npu_abi_version(void);

// Preflight compiles the actual primary model. A successfully created engine
// is returned even for fallback and must be released with
// litert_lm_engine_delete.
LITERT_LM_BRIDGE_EXPORT LiteRtLmStatusCode litert_lm_native_npu_preflight(
    const LiteRtLmEngineSettings *settings, LiteRtLmEngine **engine,
    int32_t *compatibility, int32_t *settlement);

// Version of the resolved NPU settings report (npu_resolved_settings_values.h).
// 0, or a missing export, means the report is unsupported.
LITERT_LM_BRIDGE_EXPORT int32_t
litert_lm_native_npu_resolved_settings_abi_version(void);
LITERT_LM_BRIDGE_EXPORT uint32_t
litert_lm_native_npu_resolved_settings_struct_size(void);

// Same as litert_lm_native_npu_preflight, and also reports how the executor
// resolved its NPU options. A NULL out_settings, or one whose struct_size is
// not sizeof(LiteRtLmNativeNpuResolvedSettings), fails with
// kLiteRtLmStatusInvalidArgument and is left untouched. Otherwise every other
// field is written, also when engine creation fails after resolution.
LITERT_LM_BRIDGE_EXPORT LiteRtLmStatusCode
litert_lm_native_npu_preflight_with_settings(
    const LiteRtLmEngineSettings *settings, LiteRtLmEngine **engine,
    int32_t *compatibility, int32_t *settlement,
    LiteRtLmNativeNpuResolvedSettings *out_settings);

// Each handle observes exactly one send. It may outlive its engine.
LITERT_LM_BRIDGE_EXPORT LiteRtLmNativeNpuTurn *
litert_lm_native_npu_turn_create(void);
LITERT_LM_BRIDGE_EXPORT LiteRtLmStatusCode litert_lm_native_npu_send(
    LiteRtLmNativeNpuTurn *turn, LiteRtLmConversation *conversation,
    const char *message, const char *context,
    const LiteRtLmConversationOptionalArgs *options,
    LiteRtLmJsonResponse **response);
LITERT_LM_BRIDGE_EXPORT LiteRtLmStatusCode litert_lm_native_npu_send_stream(
    LiteRtLmNativeNpuTurn *turn, LiteRtLmConversation *conversation,
    const char *message, const char *context,
    const LiteRtLmConversationOptionalArgs *options,
    LiteRtLmStreamCallback callback, void *callback_data);
LITERT_LM_BRIDGE_EXPORT int32_t
litert_lm_native_npu_turn_read(const LiteRtLmNativeNpuTurn *turn);

LITERT_LM_BRIDGE_EXPORT int32_t
litert_lm_native_npu_turn_progress_abi_version(void);
// Returns 1 after successful synchronous primary-model NPU dispatch, including
// during a stream callback, or 0 for NULL or no observation. The observation
// remains set for the handle's lifetime, including on a later error or cancel.
LITERT_LM_BRIDGE_EXPORT int32_t
litert_lm_native_npu_turn_participating(const LiteRtLmNativeNpuTurn *turn);

// Clears the caller's handle. Serialize deletion with API calls on the handle.
LITERT_LM_BRIDGE_EXPORT void
litert_lm_native_npu_turn_delete(LiteRtLmNativeNpuTurn **turn);

#ifdef __cplusplus
}
#endif
#endif
