#include "bridge/npu_observation.h"
#include "bridge/npu_placement.h"
#include "c/engine_internal.h"
#include <cassert>
#include <thread>

namespace npu = litert_lm_native::npu;
struct LiteRtLmEngine {};
struct LiteRtLmConversation {
  bool primary, cpu_only, sync, succeeds, cancelled;
  std::shared_ptr<npu::Turn> queued;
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
  turn->Finish(!c.cancelled);
}

LiteRtLmStatusCode litert_lm_conversation_send_message_stream(
    LiteRtLmConversation *c, const char *message, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmStreamCallback, void *) {
  if (!message)
    return kLiteRtLmStatusInvalidArgument;
  c->queued = std::exchange(npu::request, nullptr);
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
  auto run = [&](LiteRtLmConversation &c, int result) {
    auto *t = litert_lm_native_npu_turn_create();
    assert(litert_lm_native_npu_send(t, &c, "{}", nullptr, nullptr, nullptr) ==
           kLiteRtLmStatusOk);
    assert(litert_lm_native_npu_turn_read(t) == result);
    assert(litert_lm_native_npu_send(t, &c, "{}", nullptr, nullptr, nullptr) ==
           kLiteRtLmStatusInvalidArgument);
    litert_lm_native_npu_turn_delete(&t);
    assert(litert_lm_native_npu_turn_read(t) == kNpuTurnReleased);
  };
  run(partial, kNpuTurnParticipated);
  run(cpu, kNpuTurnCpuFallback);
  run(failed, kNpuTurnNoEvidence);
  run(async, kNpuTurnNoEvidence);
  run(auxiliary, kNpuTurnNoEvidence);
  run(cancelled, kNpuTurnAborted);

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
    litert_lm_native_npu_turn_delete(&turn);
  }

  auto *a = litert_lm_native_npu_turn_create();
  auto *b = litert_lm_native_npu_turn_create();
  litert_lm_native_npu_send_stream(a, &partial, "{}", nullptr, nullptr, nullptr,
                                   nullptr);
  litert_lm_native_npu_send_stream(b, &async, "{}", nullptr, nullptr, nullptr,
                                   nullptr);
  assert(litert_lm_native_npu_turn_read(a) == kNpuTurnPending);
  std::thread worker([&] { Generate(partial); });
  Generate(async);
  worker.join();
  assert(litert_lm_native_npu_turn_read(a) == kNpuTurnParticipated);
  assert(litert_lm_native_npu_turn_read(b) == kNpuTurnNoEvidence);
  litert_lm_native_npu_turn_delete(&a);
  litert_lm_native_npu_turn_delete(&b);
  a = litert_lm_native_npu_turn_create();
  litert_lm_native_npu_send_stream(a, &partial, "{}", nullptr, nullptr, nullptr,
                                   nullptr);
  litert_lm_native_npu_turn_delete(&a);
  run(async, kNpuTurnNoEvidence);
  Generate(partial);
}
