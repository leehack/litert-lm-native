#include "bridge/engine_slot.h"

#include <mutex>
#include <new>

struct LiteRtLmNativeEngineSlot {
  mutable std::mutex mutex;
  int references = 2;
  bool owner_released = false;
  bool used = false;
  LiteRtLmEngine *engine = nullptr;
};

namespace {

void Unreference(LiteRtLmNativeEngineSlot *slot) {
  bool last;
  {
    std::lock_guard<std::mutex> lock(slot->mutex);
    last = --slot->references == 0;
  }
  if (last)
    delete slot;
}

}  // namespace

int32_t litert_lm_native_engine_slot_abi_version(void) { return 1; }

LiteRtLmNativeEngineSlot *litert_lm_native_engine_slot_create(void) {
  return new (std::nothrow) LiteRtLmNativeEngineSlot;
}

LiteRtLmStatusCode litert_lm_native_engine_slot_create_engine(
    LiteRtLmNativeEngineSlot *slot, const LiteRtLmEngineSettings *settings) {
  if (!slot || !settings)
    return kLiteRtLmStatusInvalidArgument;
  bool refused;
  {
    std::lock_guard<std::mutex> lock(slot->mutex);
    if (slot->used)
      return kLiteRtLmStatusInvalidArgument;
    slot->used = true;
    refused = slot->owner_released;
  }
  if (refused) {
    Unreference(slot);
    return kLiteRtLmStatusInvalidArgument;
  }

  LiteRtLmEngine *engine = nullptr;
  const LiteRtLmStatusCode status = litert_lm_engine_create(settings, &engine);

  bool abandoned;
  {
    std::lock_guard<std::mutex> lock(slot->mutex);
    abandoned = slot->owner_released;
    if (!abandoned)
      slot->engine = engine;
  }
  if (abandoned && engine)
    litert_lm_engine_delete(engine);
  Unreference(slot);
  return status;
}

LiteRtLmEngine *
litert_lm_native_engine_slot_engine(const LiteRtLmNativeEngineSlot *slot) {
  if (!slot)
    return nullptr;
  std::lock_guard<std::mutex> lock(slot->mutex);
  return slot->engine;
}

void litert_lm_native_engine_slot_release(void *opaque) {
  auto *slot = static_cast<LiteRtLmNativeEngineSlot *>(opaque);
  if (!slot)
    return;
  LiteRtLmEngine *engine;
  {
    std::lock_guard<std::mutex> lock(slot->mutex);
    if (slot->owner_released)
      return;
    slot->owner_released = true;
    engine = slot->engine;
    slot->engine = nullptr;
  }
  if (engine)
    litert_lm_engine_delete(engine);
  Unreference(slot);
}

void litert_lm_native_engine_slot_forget(LiteRtLmNativeEngineSlot *slot) {
  if (!slot)
    return;
  {
    std::lock_guard<std::mutex> lock(slot->mutex);
    slot->engine = nullptr;
  }
  litert_lm_native_engine_slot_release(slot);
}
