#include "bridge/usage_observation.h"

#include <cassert>
#include <cstring>
#include <memory>
#include <thread>

namespace usage = litert_lm_native::usage;
using TurnPtr = std::shared_ptr<usage::Turn>;

static bool Same(const LiteRtLmNativeUsage &usage, uint32_t flags,
                 int64_t prompt, int64_t completion) {
  return usage.struct_size == sizeof(LiteRtLmNativeUsage) &&
         usage.flags == flags && usage.prompt_tokens == prompt &&
         usage.completion_tokens == completion &&
         usage.cached_prompt_tokens == -1;
}

static bool Unavailable(const LiteRtLmNativeUsage &value) {
  return Same(value, 0, -1, -1);
}

static bool Available(const LiteRtLmNativeUsage &value, int64_t prompt,
                      int64_t completion) {
  return Same(value, LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE, prompt, completion);
}

// Decodes `sampled` tokens of which the last `stop_length` matched a stop
// sequence, as the patched DecodeOneStep::Run reports them.
static LiteRtLmNativeUsage Turn(int64_t prompt, int sampled, int stop_length) {
  usage::Turn turn;
  turn.Prefilled(prompt);
  for (int i = 0; i < sampled; ++i)
    turn.Sampled();
  if (stop_length > 0)
    turn.Stopped(stop_length);
  return turn.Finalize();
}

static void CountsExcludeOnlyTheMatchedStopSequence() {
  assert(sizeof(LiteRtLmNativeUsage) == 32);
  assert(Unavailable(usage::Unavailable()));
  assert(Available(Turn(12, 5, 1), 12, 4));  // One-token end of generation.
  assert(Available(Turn(12, 7, 3), 12, 4));  // Three-token stop sequence.
  // A partial stop-sequence match that failed was output, so it counts.
  assert(Available(Turn(12, 6, 0), 12, 6));
  // A cap of 5: natural stop exactly at the cap vs a cutoff at it.
  assert(Available(Turn(12, 5, 1), 12, 4));
  assert(Available(Turn(12, 5, 0), 12, 5));
  // Cancelled after the prefill, before or during decode.
  assert(Available(Turn(12, 0, 0), 12, 0));
  assert(Available(Turn(12, 3, 0), 12, 3));
  // Two prefills of one turn, e.g. the message and the generation prompt.
  usage::Turn split;
  split.Prefilled(10);
  split.Prefilled(2);
  split.Sampled();
  assert(Available(split.Finalize(), 12, 1));
}

static void IncompleteOrInconsistentTurnsAreUnavailable() {
  usage::Turn not_prefilled;  // Cancelled or failed before its prefill ran.
  not_prefilled.Sampled();
  assert(Unavailable(not_prefilled.Finalize()));

  usage::Turn marked;  // Several candidates or a benchmark decode.
  marked.Prefilled(4);
  marked.Sampled();
  marked.MarkUnavailable();
  assert(Unavailable(marked.Finalize()));

  assert(Unavailable(Turn(4, 1, 2)));
  assert(Unavailable(Turn(-1, 1, 0)));
}

static void SchedulingAttributesOnlyTheTurnsOwnTasks() {
  auto turn = std::make_shared<usage::Turn>();
  TurnPtr captured;
  TurnPtr nested;
  usage::Schedule(turn, [&] {
    assert(usage::scheduling == turn);
    // An execution manager's Add*Task captures the turn and clears it, so a
    // callback it runs meanwhile, such as a KV-cache refill, gets no turn.
    {
      usage::AddingTask adding;
      captured = adding.turn;
      nested = usage::scheduling;
    }
    assert(usage::scheduling == turn);  // The next task of the turn.
    return 0;
  });
  assert(captured == turn);
  assert(nested == nullptr);
  assert(usage::scheduling == nullptr);

  usage::AddingTask refill;  // Scheduled outside any turn.
  assert(refill.turn == nullptr);
}

static void WorkerCountsAreVisibleToTheFinalCallback() {
  auto turn = std::make_shared<usage::Turn>();
  TurnPtr prefill_turn = usage::Schedule(turn, [] {
    usage::AddingTask adding;
    return adding.turn;
  });
  TurnPtr refill_turn;
  std::thread worker([&] {
    {
      usage::Scope<usage::Turn *> executing(usage::executing,
                                            prefill_turn.get());
      usage::executing->Prefilled(9);
      for (int i = 0; i < 4; ++i)
        usage::executing->Sampled();
      usage::executing->Stopped(1);
    }
    assert(usage::executing == nullptr);
    usage::AddingTask refill;
    refill_turn = refill.turn;
    usage::Scope<usage::Turn *> executing(usage::executing, refill.turn.get());
    assert(usage::executing == nullptr);
  });
  worker.join();
  assert(refill_turn == nullptr);
  assert(Available(turn->Finalize(), 9, 3));
}

int main() {
  CountsExcludeOnlyTheMatchedStopSequence();
  IncompleteOrInconsistentTurnsAreUnavailable();
  SchedulingAttributesOnlyTheTurnsOwnTasks();
  WorkerCountsAreVisibleToTheFinalCallback();
  return 0;
}
