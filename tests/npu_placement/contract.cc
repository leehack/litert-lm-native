#include "bridge/npu_observation.h"
#include "bridge/npu_placement.h"
#include "c/engine_internal.h"
#include <cassert>
#include <thread>

namespace npu = litert_lm_native::npu;
struct LiteRtLmEngine {};
struct LiteRtLmStreamChunk {};
struct LiteRtLmConversation {
  bool primary, cpu_only, sync, succeeds, cancelled;
  std::shared_ptr<npu::Turn> queued;
  LiteRtLmStreamCallback callback = nullptr;
  void *callback_data = nullptr;
};

static bool registered, admissible;
static int protocol;
static bool fail_engine_creation;
static int engine_creation_calls;

LiteRtLmStatusCode litert_lm_engine_create(const LiteRtLmEngineSettings *,
                                           LiteRtLmEngine **engine) {
  ++engine_creation_calls;
  if (fail_engine_creation) {
    npu::creating_engine->creation_failure = kNpuUnavailable;
    return kLiteRtLmStatusInvalidArgument;
  }
  static LiteRtLmEngine fake;
  npu::CompilePrimary([&] {
    auto *observation = npu::compiling_primary;
    observation->compatibility = protocol;
    observation->Settle(registered && admissible &&
                            protocol == kNpuCompatibilityUnknown,
                        registered);
    return true;
  });
  *engine = &fake;
  return kLiteRtLmStatusOk;
}

static void Generate(LiteRtLmConversation &c) {
  auto turn = std::move(c.queued);
  const auto callback = std::exchange(c.callback, nullptr);
  auto *callback_data = std::exchange(c.callback_data, nullptr);
  npu::Scope task(npu::executing, turn.get());
  npu::Scope primary(npu::invoking_primary,
                     c.primary ? npu::executing : nullptr);
  if (c.sync) {
    npu::ObserveSyncDispatch(
        [&] {
          assert(!turn->sync_dispatch.load());
          return c.succeeds ? 0 : 1;
        },
        0);
  }
  if (c.primary && c.cpu_only && c.succeeds)
    turn->cpu_only = true;
  LiteRtLmStreamChunk chunk;
  if (callback)
    callback(callback_data, &chunk);
  turn->Finish(!c.cancelled);
  if (callback)
    callback(callback_data, nullptr);
}

LiteRtLmStatusCode litert_lm_conversation_send_message_stream(
    LiteRtLmConversation *c, const char *message, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmStreamCallback callback,
    void *callback_data) {
  if (!message)
    return kLiteRtLmStatusInvalidArgument;
  c->queued = std::exchange(npu::request, nullptr);
  c->callback = callback;
  c->callback_data = callback_data;
  return kLiteRtLmStatusOk;
}

LiteRtLmStatusCode litert_lm_conversation_send_message(
    LiteRtLmConversation *c, const char *message, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmJsonResponse **) {
  if (!message)
    return kLiteRtLmStatusInvalidArgument;
  c->queued = std::exchange(npu::request, nullptr);
  Generate(*c);
  return kLiteRtLmStatusOk;
}

int main() {
  assert(litert_lm_native_npu_abi_version() == 1);
  assert(litert_lm_native_npu_turn_progress_abi_version() == 1);
  assert(litert_lm_native_npu_turn_participating(nullptr) == 0);
  litert::lm::Settings native{litert::lm::Backend::NPU};
  LiteRtLmEngineSettings settings{&native};
  LiteRtLmEngine *engine = nullptr;
  int compatibility, settlement;
  auto probe = [&](bool available, bool model, int version, int expected,
                   int graph) {
    registered = available;
    admissible = model;
    protocol = version;
    assert(litert_lm_native_npu_preflight(&settings, &engine, &compatibility,
                                          &settlement) == kLiteRtLmStatusOk);
    assert(engine && compatibility == expected && settlement == graph);
  };
  probe(false, true, kNpuCompatibilityUnknown, kNpuUnavailable,
        kNpuResolvedElsewhere);
  probe(true, false, kNpuCompatibilityUnknown,
        kNpuIncompatibleModelOrEnvironment, kNpuResolvedElsewhere);
  probe(true, true, kNpuUnsupportedProtocol, kNpuUnsupportedProtocol,
        kNpuResolvedElsewhere);
  probe(true, true, kNpuCompatibilityUnknown, kNpuCompatible,
        kNpuPartitionAdmitted);

  litert::lm::Settings cpu_native{litert::lm::Backend::CPU};
  LiteRtLmEngineSettings cpu_settings{&cpu_native};
  const int calls_before_cpu_preflight = engine_creation_calls;
  assert(litert_lm_native_npu_preflight(&cpu_settings, &engine, &compatibility,
                                       &settlement) ==
         kLiteRtLmStatusInvalidArgument);
  assert(engine_creation_calls == calls_before_cpu_preflight);
  assert(!engine && compatibility == kNpuCompatibilityUnknown &&
         settlement == kNpuSettlementUnknown);

  fail_engine_creation = true;
  assert(litert_lm_native_npu_preflight(&settings, &engine, &compatibility,
                                       &settlement) ==
         kLiteRtLmStatusInvalidArgument);
  assert(!engine && compatibility == kNpuUnavailable &&
         settlement == kNpuSettlementUnknown);

  LiteRtLmConversation partial{true, false, true, true, false, nullptr};
  LiteRtLmConversation cpu{true, true, false, true, false, nullptr};
  LiteRtLmConversation failed{true, false, true, false, false, nullptr};
  LiteRtLmConversation async{true, false, false, true, false, nullptr};
  LiteRtLmConversation auxiliary{false, false, true, true, false, nullptr};
  LiteRtLmConversation cancelled{true, false, true, true, true, nullptr};
  auto run = [&](LiteRtLmConversation &c, int result, int participating) {
    auto *t = litert_lm_native_npu_turn_create();
    assert(litert_lm_native_npu_turn_participating(t) == 0);
    assert(litert_lm_native_npu_send(t, &c, "{}", nullptr, nullptr, nullptr) ==
           kLiteRtLmStatusOk);
    assert(litert_lm_native_npu_turn_read(t) == result);
    assert(litert_lm_native_npu_turn_participating(t) == participating);
    assert(litert_lm_native_npu_send(t, &c, "{}", nullptr, nullptr, nullptr) ==
           kLiteRtLmStatusInvalidArgument);
    litert_lm_native_npu_turn_delete(&t);
    assert(litert_lm_native_npu_turn_read(t) == kNpuTurnReleased);
    assert(litert_lm_native_npu_turn_participating(t) == 0);
  };
  run(partial, kNpuTurnParticipated, 1);
  run(cpu, kNpuTurnCpuFallback, 0);
  run(failed, kNpuTurnNoEvidence, 0);
  run(async, kNpuTurnNoEvidence, 0);
  run(auxiliary, kNpuTurnNoEvidence, 0);
  run(cancelled, kNpuTurnAborted, 1);

  for (bool streaming : {false, true}) {
    auto *turn = litert_lm_native_npu_turn_create();
    auto status = streaming
                      ? litert_lm_native_npu_send_stream(
                            turn, &partial, nullptr, nullptr, nullptr, nullptr,
                            nullptr)
                      : litert_lm_native_npu_send(turn, &partial, nullptr,
                                                  nullptr, nullptr, nullptr);
    assert(status == kLiteRtLmStatusInvalidArgument);
    assert(litert_lm_native_npu_turn_read(turn) == kNpuTurnAborted);
    assert(litert_lm_native_npu_turn_participating(turn) == 0);
    litert_lm_native_npu_turn_delete(&turn);
  }

  auto *a = litert_lm_native_npu_turn_create();
  auto *b = litert_lm_native_npu_turn_create();
  struct CallbackState {
    LiteRtLmNativeNpuTurn *turn;
    int participating;
    int terminal;
    int calls = 0;
  };
  CallbackState first{a, 1, kNpuTurnParticipated};
  CallbackState second{b, 0, kNpuTurnCpuFallback};
  auto observe = [](void *data, const LiteRtLmStreamChunk *chunk) {
    auto &state = *static_cast<CallbackState *>(data);
    assert(state.calls == (chunk ? 0 : 1));
    ++state.calls;
    assert(litert_lm_native_npu_turn_participating(state.turn) ==
           state.participating);
    assert(litert_lm_native_npu_turn_read(state.turn) ==
           (chunk ? kNpuTurnPending : state.terminal));
  };
  assert(litert_lm_native_npu_send_stream(a, &partial, "{}", nullptr, nullptr,
                                         observe, &first) == kLiteRtLmStatusOk);
  assert(litert_lm_native_npu_send_stream(b, &cpu, "{}", nullptr, nullptr,
                                         observe, &second) == kLiteRtLmStatusOk);
  assert(litert_lm_native_npu_turn_read(a) == kNpuTurnPending);
  assert(litert_lm_native_npu_turn_participating(a) == 0);
  std::thread worker([&] { Generate(partial); });
  Generate(cpu);
  worker.join();
  assert(first.calls == 2 && second.calls == 2);
  assert(litert_lm_native_npu_turn_read(a) == kNpuTurnParticipated);
  assert(litert_lm_native_npu_turn_read(b) == kNpuTurnCpuFallback);
  litert_lm_native_npu_turn_delete(&a);
  litert_lm_native_npu_turn_delete(&b);
  a = litert_lm_native_npu_turn_create();
  litert_lm_native_npu_send_stream(a, &partial, "{}", nullptr, nullptr, nullptr,
                                   nullptr);
  litert_lm_native_npu_turn_delete(&a);
  run(async, kNpuTurnNoEvidence, 0);
  Generate(partial);
}
