#ifndef LITERT_LM_NATIVE_USAGE_OBSERVATION_H_
#define LITERT_LM_NATIVE_USAGE_OBSERVATION_H_

#include <atomic>
#include <cstdint>
#include <memory>
#include <utility>

#include "bridge/usage_values.h"

namespace litert_lm_native::usage {

inline LiteRtLmNativeUsage Unavailable() {
  return {sizeof(LiteRtLmNativeUsage), 0, -1, -1, -1};
}

// Token counts of one conversation turn. Its prefill and decode tasks write
// them on execution-manager threads before the turn's final callback reads
// them.
struct Turn {
  std::atomic<int64_t> prompt_tokens{0};
  std::atomic<int64_t> sampled_tokens{0};
  std::atomic<int64_t> stop_tokens{0};
  std::atomic<bool> prefilled{false};
  std::atomic<bool> unavailable{false};

  void Prefilled(int64_t tokens) {
    prompt_tokens += tokens;
    prefilled = true;
  }
  void Sampled() { ++sampled_tokens; }
  // A matched stop sequence's tokens were sampled but are not output.
  void Stopped(int64_t stop_sequence_length) {
    stop_tokens += stop_sequence_length;
  }
  void MarkUnavailable() { unavailable = true; }

  LiteRtLmNativeUsage Finalize() const {
    const int64_t prompt = prompt_tokens.load();
    const int64_t sampled = sampled_tokens.load();
    const int64_t stop = stop_tokens.load();
    if (unavailable.load() || !prefilled.load() || prompt < 0 || stop < 0 ||
        sampled < stop) {
      return Unavailable();
    }
    return {sizeof(LiteRtLmNativeUsage), LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE,
            prompt, sampled - stop, -1};
  }
};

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

// Tasks scheduled while `scheduling` is set belong to that turn; execution
// managers capture it and set `executing` while they run the task. A
// background KV-cache refill is scheduled without it.
inline thread_local std::shared_ptr<Turn> scheduling;
inline thread_local Turn *executing = nullptr;

template <class F> auto Schedule(std::shared_ptr<Turn> turn, F schedule) {
  Scope<std::shared_ptr<Turn>> scope(scheduling, std::move(turn));
  return schedule();
}

// Held by an execution manager's Add*Task: captures the scheduling turn and
// clears it until the call returns, so a callback the manager runs meanwhile
// schedules nothing for the turn.
struct AddingTask {
  std::shared_ptr<Turn> turn = scheduling;
  Scope<std::shared_ptr<Turn>> leave{scheduling, nullptr};
};

} // namespace litert_lm_native::usage
#endif
