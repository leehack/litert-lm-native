#ifndef LITERT_LM_NATIVE_NPU_OBSERVATION_H_
#define LITERT_LM_NATIVE_NPU_OBSERVATION_H_

#include <atomic>
#include <cstdint>
#include <memory>
#include <optional>
#include <utility>

#include "bridge/npu_placement_values.h"
#include "bridge/npu_resolved_settings_values.h"

namespace litert_lm_native::npu {
template <class T> class Scope {
public:
  Scope(T &slot, T value)
      : slot_(slot), saved_(std::exchange(slot, std::move(value))) {}
  ~Scope() { slot_ = std::move(saved_); }
  Scope(const Scope &) = delete;
  Scope &operator=(const Scope &) = delete;

private:
  T &slot_;
  T saved_;
};

struct Compilation {
  int compatibility = kNpuCompatibilityUnknown;
  int settlement = kNpuSettlementUnknown;

  int creation_failure = kNpuCompatibilityUnknown;
  LiteRtLmNativeNpuResolvedSettings resolved_settings{};

  void Settle(bool admitted, bool registered) {
    settlement = admitted ? kNpuPartitionAdmitted : kNpuResolvedElsewhere;
    if (compatibility == kNpuCompatibilityUnknown) {
      compatibility = admitted     ? kNpuCompatible
                      : registered ? kNpuIncompatibleModelOrEnvironment
                                   : kNpuUnavailable;
    }
  }
};
inline thread_local Compilation *creating_engine = nullptr;
inline thread_local Compilation *compiling_primary = nullptr;

template <class F> auto CompilePrimary(F compile) {
  Scope scope(compiling_primary, creating_engine);
  return compile();
}

struct NpuOptions {
  uint32_t present = 0;
  uint32_t values = 0;

  void Add(uint32_t option, bool has_value, bool value) {
    if (!has_value)
      return;
    present |= option;
    if (value)
      values |= option;
  }
  void Add(uint32_t option, const std::optional<bool> &value) {
    Add(option, value.has_value(), value.value_or(false));
  }
};

// Reads the five NpuConfig options; unset options stay absent.
template <class Config> NpuOptions ConfiguredOptions(const Config &config) {
  NpuOptions options;
  options.Add(LITERT_LM_NATIVE_NPU_OPT_NEON_GREEDY_SAMPLING,
              config.enable_neon_for_npu_greedy_sampling);
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_MASKING, config.use_hw_masking_for_npu);
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE,
              config.use_hw_cache_update_for_npu);
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_PLE, config.use_hw_ple_for_npu);
  options.Add(LITERT_LM_NATIVE_NPU_OPT_NON_GREEDY_SAMPLING,
              config.enable_npu_non_greedy_sampling);
  return options;
}

// Reads the same options from an LlmNpuExecutorMetadata message.
template <class Metadata> NpuOptions MetadataOptions(const Metadata &metadata) {
  NpuOptions options;
  options.Add(LITERT_LM_NATIVE_NPU_OPT_NEON_GREEDY_SAMPLING,
              metadata.has_enable_neon_for_npu_greedy_sampling(),
              metadata.enable_neon_for_npu_greedy_sampling());
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_MASKING,
              metadata.has_use_hw_masking_for_npu(),
              metadata.use_hw_masking_for_npu());
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE,
              metadata.has_use_hw_cache_update_for_npu(),
              metadata.use_hw_cache_update_for_npu());
  options.Add(LITERT_LM_NATIVE_NPU_OPT_HW_PLE, metadata.has_use_hw_ple_for_npu(),
              metadata.use_hw_ple_for_npu());
  options.Add(LITERT_LM_NATIVE_NPU_OPT_NON_GREEDY_SAMPLING,
              metadata.has_enable_npu_non_greedy_sampling(),
              metadata.enable_npu_non_greedy_sampling());
  return options;
}

// Records option resolution for the engine being created, if any.
class ResolvedSettingsRecorder {
public:
  ResolvedSettingsRecorder()
      : settings_(creating_engine ? &creating_engine->resolved_settings
                                  : nullptr) {}

  void GenericPluginPath() {
    if (settings_)
      settings_->flags |= LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_AVAILABLE |
                          LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_GENERIC_PLUGIN_PATH;
  }
  void Configured(NpuOptions options) {
    if (!settings_)
      return;
    settings_->explicit_override_mask = options.present;
    settings_->explicit_value_mask = options.values;
  }
  void ExecutorMetadata() {
    if (settings_)
      settings_->flags |= LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_EXECUTOR_METADATA;
  }
  void NpuMetadata(NpuOptions options) {
    if (!settings_)
      return;
    settings_->flags |= LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_HAS_NPU_METADATA;
    settings_->metadata_present_mask = options.present;
    settings_->metadata_value_mask = options.values;
  }
  // `resolved` holds the options after metadata resolution; masking and cache
  // updates are what the executor selected.
  void Resolved(NpuOptions resolved, bool uses_ringbuffer, bool hw_masking,
                bool hw_cache_update) {
    if (!settings_)
      return;
    constexpr uint32_t selected = LITERT_LM_NATIVE_NPU_OPT_HW_MASKING |
                                  LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE;
    uint32_t mask = resolved.values & ~selected;
    if (hw_masking)
      mask |= LITERT_LM_NATIVE_NPU_OPT_HW_MASKING;
    if (hw_cache_update)
      mask |= LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE;
    settings_->resolved_mask = mask;
    settings_->flags |= LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_AVAILABLE;
    if (uses_ringbuffer) {
      settings_->flags |= LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_USES_RINGBUFFER;
      if (!(resolved.values & LITERT_LM_NATIVE_NPU_OPT_HW_CACHE_UPDATE))
        settings_->flags |=
            LITERT_LM_NATIVE_NPU_SETTINGS_FLAG_RINGBUFFER_FORCED_CACHE_UPDATE;
    }
  }

private:
  LiteRtLmNativeNpuResolvedSettings *settings_;
};

struct Turn {
  std::atomic<bool> started{false};
  std::atomic<bool> sync_dispatch{false};
  std::atomic<bool> cpu_only{false};
  std::atomic<int> result{kNpuTurnPending};

  void Finish(bool ok) {
    if (!ok) {
      result.store(kNpuTurnAborted);
      return;
    }
    int pending = kNpuTurnPending;
    int value = kNpuTurnNoEvidence;
    if (sync_dispatch.load())
      value = kNpuTurnParticipated;
    else if (cpu_only.load())
      value = kNpuTurnCpuFallback;
    result.compare_exchange_strong(pending, value);
  }
};

// The send boundary consumes request once. Scheduling captures a shared
// reference for the worker and never attributes a background KV-cache refill.
inline thread_local std::shared_ptr<Turn> request;
inline thread_local std::shared_ptr<Turn> scheduling;
inline thread_local Turn *executing = nullptr;
inline thread_local Turn *invoking_primary = nullptr;
template <class F, class Status>
auto ObserveSyncDispatch(F invoke, Status success) {
  auto status = invoke();
  if (status == success && invoking_primary)
    invoking_primary->sync_dispatch.store(true);
  return status;
}

} // namespace litert_lm_native::npu
#endif
