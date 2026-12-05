// Runs the patched executor's option resolution, extracted from
// npu_resolved_settings_v0201.patch, against fake upstream types.
#include "bridge/npu_observation.h"
#include "bridge/npu_placement.h"
#include "c/engine_internal.h"

#include <cassert>
#include <cstring>
#include <iostream>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

namespace npu = litert_lm_native::npu;

static std::ostringstream warnings;
#define WARNING 1
#define INFO 0
static std::ostream &Log(int severity) {
  return severity == WARNING ? static_cast<std::ostream &>(warnings) : std::cerr;
}
#define ABSL_LOG(severity) Log(severity)
#define ABSL_LOG_IF(severity, condition)                                       \
  if (condition) ABSL_LOG(severity)

namespace absl {
struct Status {
  bool ok_ = true;
  bool ok() const { return ok_; }
};
inline std::ostream &operator<<(std::ostream &out, const Status &) {
  return out << "error";
}
inline Status OkStatus() { return {}; }
template <class T> struct StatusOr {
  bool ok_;
  T value;
  bool ok() const { return ok_; }
  const T &operator*() const { return value; }
  const T *operator->() const { return &value; }
};
} // namespace absl

namespace litert::lm {
struct NpuConfig {
  bool use_generic_litert_compiler_plugin = false;
  std::optional<bool> enable_neon_for_npu_greedy_sampling;
  std::optional<bool> use_hw_masking_for_npu;
  std::optional<bool> use_hw_cache_update_for_npu;
  std::optional<bool> use_hw_ple_for_npu;
  std::optional<bool> enable_npu_non_greedy_sampling;
  bool enable_npu_debug_logging = false;
};

#define FAKE_FIELD(name)                                                       \
  std::optional<bool> name##_;                                                 \
  bool has_##name() const { return name##_.has_value(); }                      \
  bool name() const { return name##_.value_or(false); }
struct LlmNpuExecutorMetadata {
  FAKE_FIELD(enable_neon_for_npu_greedy_sampling)
  FAKE_FIELD(use_hw_masking_for_npu)
  FAKE_FIELD(use_hw_cache_update_for_npu)
  FAKE_FIELD(use_hw_ple_for_npu)
  FAKE_FIELD(enable_npu_non_greedy_sampling)
};

struct ExecutorMetadata {
  std::optional<LlmNpuExecutorMetadata> npu;
  bool has_llm_npu_executor_metadata() const { return npu.has_value(); }
  const LlmNpuExecutorMetadata &llm_npu_executor_metadata() const {
    return *npu;
  }
};

struct ModelResources {
  std::optional<ExecutorMetadata> metadata;
  absl::StatusOr<const ExecutorMetadata *> GetExecutorMetadata() const {
    return {true, metadata ? &*metadata : nullptr};
  }
};

// Upstream LlmExecutorSettings::ResolveNpuSettings: metadata fills only the
// options the settings leave unset.
struct LlmExecutorSettings {
  NpuConfig config;
  template <class T> absl::StatusOr<T> GetBackendConfig() const {
    return {true, config};
  }
  absl::Status ResolveNpuSettings(const LlmNpuExecutorMetadata &metadata) {
    auto fill = [](std::optional<bool> &option, bool has, bool value) {
      if (!option && has)
        option = value;
    };
    fill(config.enable_neon_for_npu_greedy_sampling,
         metadata.has_enable_neon_for_npu_greedy_sampling(),
         metadata.enable_neon_for_npu_greedy_sampling());
    fill(config.use_hw_masking_for_npu, metadata.has_use_hw_masking_for_npu(),
         metadata.use_hw_masking_for_npu());
    fill(config.use_hw_cache_update_for_npu,
         metadata.has_use_hw_cache_update_for_npu(),
         metadata.use_hw_cache_update_for_npu());
    fill(config.use_hw_ple_for_npu, metadata.has_use_hw_ple_for_npu(),
         metadata.use_hw_ple_for_npu());
    fill(config.enable_npu_non_greedy_sampling,
         metadata.has_enable_npu_non_greedy_sampling(),
         metadata.enable_npu_non_greedy_sampling());
    return absl::OkStatus();
  }
};

enum class MaskUpdateMethod { kModel, kWH };
enum class KVCacheUpdateMethod { kModel, kWH };
struct Layout {
  bool uses_ringbuffer;
};
struct ContextGroup {
  Layout layout;
};

static void ResolveOptions(const LlmExecutorSettings &executor_settings,
                           ModelResources &resources, bool uses_ringbuffer) {
  std::vector<ContextGroup> context_groups{{{uses_ringbuffer}}};
#include "settings_resolution.inc"
#include "method_selection.inc"
  (void)mask_update_method;
  (void)cache_update_method;
}

static void TakeGenericPluginPath() {
#include "generic_plugin_path.inc"
}
} // namespace litert::lm

struct Scenario {
  litert::lm::NpuConfig settings;
  std::optional<litert::lm::ExecutorMetadata> metadata;
  bool uses_ringbuffer = false;
  bool generic = false;
  bool fail_after_resolution = false;
};
static Scenario scenario;

LiteRtLmStatusCode litert_lm_engine_create(const LiteRtLmEngineSettings *,
                                           LiteRtLmEngine **engine) {
  if (scenario.generic) {
    litert::lm::TakeGenericPluginPath();
  } else {
    litert::lm::LlmExecutorSettings settings{scenario.settings};
    litert::lm::ModelResources resources{scenario.metadata};
    litert::lm::ResolveOptions(settings, resources, scenario.uses_ringbuffer);
  }
  if (scenario.fail_after_resolution)
    return kLiteRtLmStatusInvalidArgument;
  static LiteRtLmEngine *fake = reinterpret_cast<LiteRtLmEngine *>(&scenario);
  *engine = fake;
  return kLiteRtLmStatusOk;
}

LiteRtLmStatusCode litert_lm_conversation_send_message(
    LiteRtLmConversation *, const char *, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmJsonResponse **) {
  return kLiteRtLmStatusUnimplemented;
}
LiteRtLmStatusCode litert_lm_conversation_send_message_stream(
    LiteRtLmConversation *, const char *, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmStreamCallback, void *) {
  return kLiteRtLmStatusUnimplemented;
}

enum : uint32_t {
  kNeon = LITERT_LM_NATIVE_NPU_OPT_NEON_GREEDY_SAMPLING,
  kMasking = LITERT_LM_NATIVE_NPU_OPT_HW_MASKING,
  kCache = LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE,
  kPle = LITERT_LM_NATIVE_NPU_OPT_HW_PLE,
  kNonGreedy = LITERT_LM_NATIVE_NPU_OPT_NON_GREEDY_SAMPLING,
  kAll = kNeon | kMasking | kCache | kPle | kNonGreedy,
  kAvailable = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_AVAILABLE,
  kGeneric = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_GENERIC_PLUGIN_PATH,
  kExecutorMetadata = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_EXECUTOR_METADATA,
  kNpuMetadata = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_NPU_METADATA,
  kRingbuffer = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_USES_RINGBUFFER,
  kForced = LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_RINGBUFFER_FORCED_CACHE_UPDATE,
};

static litert::lm::Settings native{litert::lm::Backend::NPU};
static LiteRtLmEngineSettings engine_settings{&native};

static LiteRtLmNativeNpuResolvedSettings Probe(LiteRtLmStatusCode expected) {
  warnings.str("");
  LiteRtLmNativeNpuResolvedSettings out;
  std::memset(&out, 0xA5, sizeof(out));
  out.struct_size = sizeof(out);
  LiteRtLmEngine *engine = nullptr;
  int32_t compatibility, settlement;
  assert(litert_lm_native_npu_preflight_with_settings(
             &engine_settings, &engine, &compatibility, &settlement, &out) ==
         expected);
  assert(out.struct_size == sizeof(out) && out.reserved == 0);
  return out;
}

static bool WarnedMissingMetadata() {
  return warnings.str().find("no LlmNpuExecutorMetadata") != std::string::npos;
}

static litert::lm::ExecutorMetadata Metadata(
    std::optional<bool> neon, std::optional<bool> masking,
    std::optional<bool> cache, std::optional<bool> ple,
    std::optional<bool> non_greedy) {
  return {litert::lm::LlmNpuExecutorMetadata{neon, masking, cache, ple,
                                             non_greedy}};
}

int main() {
  assert(litert_lm_native_npu_resolved_settings_abi_version() == 1);
  assert(litert_lm_native_npu_resolved_settings_struct_size() == 32);
#ifndef __ANDROID__
  auto unsupported = Probe(kLiteRtLmStatusUnimplemented);
  assert(unsupported.flags == 0 && unsupported.resolved_mask == 0);
  return 0;
#endif

  // Metadata enables every handwritten option.
  scenario = {{}, Metadata(true, true, true, true, true)};
  auto out = Probe(kLiteRtLmStatusOk);
  assert(out.flags == (kAvailable | kExecutorMetadata | kNpuMetadata));
  assert(out.metadata_present_mask == kAll && out.metadata_value_mask == kAll);
  assert(out.explicit_override_mask == 0 && out.explicit_value_mask == 0);
  assert(out.resolved_mask == kAll && !WarnedMissingMetadata());

  // Partial metadata: unset options resolve to false.
  scenario = {{}, Metadata(true, std::nullopt, false, std::nullopt, true)};
  out = Probe(kLiteRtLmStatusOk);
  assert(out.metadata_present_mask == (kNeon | kCache | kNonGreedy));
  assert(out.metadata_value_mask == (kNeon | kNonGreedy));
  assert(out.resolved_mask == (kNeon | kNonGreedy));

  // Older bundle: executor metadata without the NPU message.
  scenario = {{}, litert::lm::ExecutorMetadata{}};
  out = Probe(kLiteRtLmStatusOk);
  assert(out.flags == (kAvailable | kExecutorMetadata));
  assert(out.metadata_present_mask == 0 && out.resolved_mask == 0);
  assert(WarnedMissingMetadata());

  // No executor metadata at all, with a ringbuffer KV cache.
  scenario = {{}, std::nullopt, true};
  out = Probe(kLiteRtLmStatusOk);
  assert(out.flags == (kAvailable | kRingbuffer | kForced));
  assert(out.resolved_mask == kCache && WarnedMissingMetadata());

  // A ringbuffer overrides an explicit false.
  scenario = {{}, Metadata(true, true, true, true, true), true};
  scenario.settings.use_hw_cache_update_for_npu = false;
  out = Probe(kLiteRtLmStatusOk);
  assert(out.flags & kForced);
  assert(out.explicit_override_mask == kCache && out.explicit_value_mask == 0);
  assert(out.resolved_mask == kAll);

  // A ringbuffer the resolved option already requests is not forced.
  scenario = {{}, Metadata(std::nullopt, std::nullopt, true, std::nullopt,
                           std::nullopt), true};
  out = Probe(kLiteRtLmStatusOk);
  assert((out.flags & (kRingbuffer | kForced)) == kRingbuffer);
  assert(out.resolved_mask == kCache);

  // Explicit settings take precedence over metadata.
  scenario = {{}, Metadata(true, true, true, true, true)};
  scenario.settings.use_hw_masking_for_npu = false;
  scenario.settings.use_hw_ple_for_npu = false;
  scenario.settings.enable_neon_for_npu_greedy_sampling = true;
  out = Probe(kLiteRtLmStatusOk);
  assert(out.explicit_override_mask == (kMasking | kPle | kNeon));
  assert(out.explicit_value_mask == kNeon);
  assert(out.resolved_mask == (kNeon | kCache | kNonGreedy));

  // Generic compiler-plugin path: no handwritten options.
  scenario = {};
  scenario.generic = true;
  out = Probe(kLiteRtLmStatusOk);
  assert(out.flags == (kAvailable | kGeneric) && out.resolved_mask == 0);

  // Resolution stays observable when engine creation fails afterwards.
  scenario = {{}, litert::lm::ExecutorMetadata{}};
  scenario.fail_after_resolution = true;
  out = Probe(kLiteRtLmStatusInvalidArgument);
  assert(out.flags == (kAvailable | kExecutorMetadata));

  // Invalid arguments leave out_settings untouched.
  LiteRtLmEngine *engine = nullptr;
  int32_t compatibility = -1, settlement = -1;
  assert(litert_lm_native_npu_preflight_with_settings(
             &engine_settings, &engine, &compatibility, &settlement,
             nullptr) == kLiteRtLmStatusInvalidArgument);
  assert(!engine && compatibility == kNpuCompatibilityUnknown &&
         settlement == kNpuSettlementUnknown);
  for (uint32_t size : {0u, 31u, 33u, 64u}) {
    LiteRtLmNativeNpuResolvedSettings wrong;
    std::memset(&wrong, 0xA5, sizeof(wrong));
    wrong.struct_size = size;
    assert(litert_lm_native_npu_preflight_with_settings(
               &engine_settings, &engine, &compatibility, &settlement,
               &wrong) == kLiteRtLmStatusInvalidArgument);
    assert(wrong.struct_size == size && wrong.flags == 0xA5A5A5A5u);
  }

  // A non-NPU engine reports nothing.
  litert::lm::Settings cpu{litert::lm::Backend::CPU};
  LiteRtLmEngineSettings cpu_settings{&cpu};
  LiteRtLmNativeNpuResolvedSettings none;
  std::memset(&none, 0xA5, sizeof(none));
  none.struct_size = sizeof(none);
  assert(litert_lm_native_npu_preflight_with_settings(
             &cpu_settings, &engine, &compatibility, &settlement, &none) ==
         kLiteRtLmStatusInvalidArgument);
  assert(none.flags == 0 && none.resolved_mask == 0 && none.reserved == 0);
}
