#include "bridge/npu_placement.h"

#include <new>

#include "bridge/npu_observation.h"
#ifdef __ANDROID__
#include "c/engine_internal.h"
#endif

namespace npu = litert_lm_native::npu;

static_assert(sizeof(LiteRtLmNativeNpuResolvedSettings) == 32,
              "resolved NPU settings ABI v1 is 32 bytes");

struct LiteRtLmNativeNpuTurn {
  std::shared_ptr<npu::Turn> state;
};

int32_t litert_lm_native_npu_abi_version(void) { return 1; }

static LiteRtLmStatusCode Preflight(const LiteRtLmEngineSettings *settings,
                                    LiteRtLmEngine **engine,
                                    int32_t *compatibility,
                                    int32_t *settlement,
                                    npu::Compilation &observation) {
  if (engine)
    *engine = nullptr;
  if (compatibility)
    *compatibility = kNpuCompatibilityUnknown;
  if (settlement)
    *settlement = kNpuSettlementUnknown;
  if (!settings || !engine || !compatibility || !settlement)
    return kLiteRtLmStatusInvalidArgument;
#ifdef __ANDROID__
  if (!settings->settings ||
      settings->settings->GetMainExecutorSettings().GetBackend() !=
          litert::lm::Backend::NPU) {
    return kLiteRtLmStatusInvalidArgument;
  }
  npu::Scope scope(npu::creating_engine, &observation);
  auto status = litert_lm_engine_create(settings, engine);
  if (status != kLiteRtLmStatusOk) {
    observation.settlement = kNpuSettlementUnknown;
    if (observation.compatibility == kNpuCompatible ||
        observation.compatibility == kNpuCompatibilityUnknown) {
      observation.compatibility = observation.creation_failure;
    }
  }
  *compatibility = observation.compatibility;
  *settlement = observation.settlement;
  return status;
#else
  (void)observation;
  *compatibility = kNpuUnavailable;
  return kLiteRtLmStatusUnimplemented;
#endif
}

LiteRtLmStatusCode
litert_lm_native_npu_preflight(const LiteRtLmEngineSettings *settings,
                               LiteRtLmEngine **engine, int32_t *compatibility,
                               int32_t *settlement) {
  npu::Compilation observation;
  return Preflight(settings, engine, compatibility, settlement, observation);
}

int32_t litert_lm_native_npu_resolved_settings_abi_version(void) { return 1; }

uint32_t litert_lm_native_npu_resolved_settings_struct_size(void) {
  return sizeof(LiteRtLmNativeNpuResolvedSettings);
}

LiteRtLmStatusCode litert_lm_native_npu_preflight_with_settings(
    const LiteRtLmEngineSettings *settings, LiteRtLmEngine **engine,
    int32_t *compatibility, int32_t *settlement,
    LiteRtLmNativeNpuResolvedSettings *out_settings) {
  if (!out_settings || out_settings->struct_size != sizeof(*out_settings)) {
    if (engine)
      *engine = nullptr;
    if (compatibility)
      *compatibility = kNpuCompatibilityUnknown;
    if (settlement)
      *settlement = kNpuSettlementUnknown;
    return kLiteRtLmStatusInvalidArgument;
  }
  npu::Compilation observation;
  auto status =
      Preflight(settings, engine, compatibility, settlement, observation);
  *out_settings = observation.resolved_settings;
  out_settings->struct_size = sizeof(*out_settings);
  return status;
}

LiteRtLmNativeNpuTurn *litert_lm_native_npu_turn_create(void) {
  try {
    return new LiteRtLmNativeNpuTurn{std::make_shared<npu::Turn>()};
  } catch (const std::bad_alloc &) {
    return nullptr;
  }
}

template <class F>
static LiteRtLmStatusCode Observe(LiteRtLmNativeNpuTurn *turn, F send) {
  if (!turn || turn->state->started.exchange(true))
    return kLiteRtLmStatusInvalidArgument;
#ifndef __ANDROID__
  turn->state->Finish(false);
  return kLiteRtLmStatusUnimplemented;
#else
  auto state = turn->state;
  npu::Scope scope(npu::request, state);
  auto status = send();
  if (status != kLiteRtLmStatusOk)
    state->Finish(false);
  return status;
#endif
}

LiteRtLmStatusCode
litert_lm_native_npu_send(LiteRtLmNativeNpuTurn *turn,
                          LiteRtLmConversation *conversation,
                          const char *message, const char *context,
                          const LiteRtLmConversationOptionalArgs *options,
                          LiteRtLmJsonResponse **response) {
  if (response)
    *response = nullptr;
  return Observe(turn, [&] {
    return litert_lm_conversation_send_message(conversation, message, context,
                                               options, response);
  });
}

LiteRtLmStatusCode litert_lm_native_npu_send_stream(
    LiteRtLmNativeNpuTurn *turn, LiteRtLmConversation *conversation,
    const char *message, const char *context,
    const LiteRtLmConversationOptionalArgs *options,
    LiteRtLmStreamCallback callback, void *callback_data) {
  return Observe(turn, [&] {
    return litert_lm_conversation_send_message_stream(
        conversation, message, context, options, callback, callback_data);
  });
}

int32_t litert_lm_native_npu_turn_read(const LiteRtLmNativeNpuTurn *turn) {
  return turn ? turn->state->result.load() : kNpuTurnReleased;
}

int32_t litert_lm_native_npu_turn_progress_abi_version(void) { return 1; }

int32_t litert_lm_native_npu_turn_participating(
    const LiteRtLmNativeNpuTurn *turn) {
  return turn && turn->state->sync_dispatch.load();
}

void litert_lm_native_npu_turn_delete(LiteRtLmNativeNpuTurn **turn) {
  if (turn)
    delete std::exchange(*turn, nullptr);
}
