#ifndef LITERT_LM_NATIVE_NPU_RESOLVED_SETTINGS_VALUES_H_
#define LITERT_LM_NATIVE_NPU_RESOLVED_SETTINGS_VALUES_H_

#include <stdint.h>

enum {
  // The specialized executor finished resolving its options, or the engine
  // took the generic compiler-plugin path. Read the masks only when this
  // flag is set.
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_AVAILABLE = 1u << 0,
  // No TF_LITE_AUX section: the handwritten options below do not apply.
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_GENERIC_PLUGIN_PATH = 1u << 1,
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_EXECUTOR_METADATA = 1u << 2,
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_NPU_METADATA = 1u << 3,
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_USES_RINGBUFFER = 1u << 4,
  // A ringbuffer KV cache required handwritten cache updates that the
  // resolved option did not request.
  LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_RINGBUFFER_FORCED_CACHE_UPDATE = 1u << 5,
};

// Option bits shared by every mask.
enum {
  LITERT_LM_NATIVE_NPU_OPT_NEON_GREEDY_SAMPLING = 1u << 0,
  LITERT_LM_NATIVE_NPU_OPT_HW_MASKING = 1u << 1,
  LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE = 1u << 2,
  LITERT_LM_NATIVE_NPU_OPT_HW_PLE = 1u << 3,
  LITERT_LM_NATIVE_NPU_OPT_NON_GREEDY_SAMPLING = 1u << 4,
};

// 32 bytes with no padding on every supported ABI. Callers set struct_size to
// sizeof(LiteRtLmNativeNpuResolvedSettings) before passing it to a getter.
typedef struct LiteRtLmNativeNpuResolvedSettings {
  uint32_t struct_size;
  uint32_t flags;
  // Options the model's LlmNpuExecutorMetadata sets, and their values.
  uint32_t metadata_present_mask;
  uint32_t metadata_value_mask;
  // Options the engine settings set before metadata resolution, and their
  // values. A set option takes precedence over metadata.
  uint32_t explicit_override_mask;
  uint32_t explicit_value_mask;
  // Options the executor uses. Unset options resolve to false.
  uint32_t resolved_mask;
  uint32_t reserved;
} LiteRtLmNativeNpuResolvedSettings;

#endif
