#ifndef LITERT_LM_NATIVE_NPU_OBSERVATION_H_
#define LITERT_LM_NATIVE_NPU_OBSERVATION_H_

#include <atomic>
#include <memory>
#include <utility>

#include "bridge/npu_placement_values.h"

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
