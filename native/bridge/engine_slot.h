#ifndef LITERT_LM_NATIVE_ENGINE_SLOT_H_
#define LITERT_LM_NATIVE_ENGINE_SLOT_H_

#include "bridge/litert_lm_bridge.h"
#include "c/engine.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct LiteRtLmNativeEngineSlot LiteRtLmNativeEngineSlot;

// 1 means this contract. 0, or a missing export, means it is unsupported.
// Probe all six exports before using any of them.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_engine_slot_abi_version(void);

// Returns a slot that holds the owner reference and a creation reference, or
// NULL on allocation failure. The creation reference keeps the slot valid for
// the thread that will call litert_lm_native_engine_slot_create_engine, so the
// owner can be released at any time, such as by a finalizer, even before that
// thread has started. litert_lm_native_engine_slot_create_engine consumes it. A
// slot whose create_engine is never called stays allocated.
LITERT_LM_BRIDGE_EXPORT LiteRtLmNativeEngineSlot *
litert_lm_native_engine_slot_create(void);

// Runs litert_lm_engine_create(settings, &engine) on the calling thread, once
// per slot, and returns its status. The slot keeps the result, also the
// partial engine of a failed create, until the owner reference is released.
// If the owner reference is released while the create runs, the result is
// deleted before this function returns. If it was released before the call,
// nothing is created and kLiteRtLmStatusInvalidArgument is returned. A NULL
// slot or settings, and a slot used before, also fail with
// kLiteRtLmStatusInvalidArgument. The slot does not read or reset the thread's
// last error after the create, so the caller can still copy it.
LITERT_LM_BRIDGE_EXPORT LiteRtLmStatusCode
litert_lm_native_engine_slot_create_engine(
    LiteRtLmNativeEngineSlot *slot, const LiteRtLmEngineSettings *settings);

// Borrows the engine the slot holds, or NULL when it holds none, has been
// forgotten or released, or its create is still running. The caller must keep
// the owner reference until it has taken over the engine.
LITERT_LM_BRIDGE_EXPORT LiteRtLmEngine *
litert_lm_native_engine_slot_engine(const LiteRtLmNativeEngineSlot *slot);

// Releases the owner reference; also usable as a NativeFinalizer callback
// (void (*)(void *)). Deletes a held engine. A create that is still running
// deletes its engine when it returns, and the slot is freed with its last
// reference. NULL is ignored.
LITERT_LM_BRIDGE_EXPORT void litert_lm_native_engine_slot_release(void *slot);

// Gives the engine the slot holds to the caller without deleting it, then
// releases the owner reference. The caller owns the engine from then on.
LITERT_LM_BRIDGE_EXPORT void
litert_lm_native_engine_slot_forget(LiteRtLmNativeEngineSlot *slot);

#ifdef __cplusplus
}
#endif
#endif
