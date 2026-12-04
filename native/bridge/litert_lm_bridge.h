#ifndef LITERT_LM_BRIDGE_H_
#define LITERT_LM_BRIDGE_H_

#include <stdint.h>

#include "usage_values.h"

#if defined(_WIN32)
#define LITERT_LM_BRIDGE_EXPORT __declspec(dllexport)
#else
#define LITERT_LM_BRIDGE_EXPORT __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

struct LiteRtLmConversation;

// Version 1 exposes a sticky, allocation-free copy-failure status independently
// of the callback ABI and native finish reason. Missing/unknown versions cannot
// establish lossless callback delivery.
LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_allocation_failure_abi_version(void);

// Returns 1 if any non-NULL text/error failed to copy, otherwise 0. Set before
// forwarding the affected callback; never reset, including on a clean final.
// NULL returns 1 (fail closed). A non-NULL argument must be a live proxy from
// stream_proxy_create. Read after the actual final callback and callback drain,
// before stream_proxy_delete; deletion must not race a read or callback.
// Strings delivered by callbacks retain stream_proxy_free_string ownership.
LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_has_allocation_failure(
    const void *callback_data);

// 1 means LiteRT is compiled into this runtime binary, which imports no
// separate libLiteRt, so LiteRT-LM's external and in-memory weight handoff to
// LiteRT is ABI-valid (#111). 0 means that is not established. A runtime that
// lacks this export predates the marker and must be treated as 0.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_in_process_litert_abi_version(void);

// Version 1 defines a text-LoRA capability probe. Consumers must refuse text
// LoRA if either export is absent, the ABI is unknown, or support is not 1.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_text_lora_abi_version(void);

// Returns 1 only for builds with qualified executor support for text adapters.
// A successful litert_lm_session_config_set_lora_path call only opens the file.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_supports_text_lora(void);

// Version 1 reports exact prompt and completion token counts per conversation
// turn (usage_values.h). 0, or a missing export, means usage is unsupported.
// Independent of the finish-reason and callback ABIs.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_usage_abi_version(void);

// sizeof(LiteRtLmNativeUsage) in this runtime; 32 for version 1.
LITERT_LM_BRIDGE_EXPORT uint32_t litert_lm_native_usage_struct_size(void);

// Usage getters return 1 when the turn's counts are available. Otherwise they
// return 0 and, when out_usage->struct_size matches, write flags 0 and -1
// counts; a NULL or mismatched out_usage is left untouched.
//
// prompt_tokens counts the tokens the turn prefilled: its rendered message
// including multimodal tokens, plus, on a conversation's first turn, the start
// token and any preface not prefilled when the conversation was created.
// Context kept from earlier turns is not counted. completion_tokens counts
// sampled tokens, excluding a matched end-of-generation sequence and
// speculative tokens rolled back after a stop or budget. A cancelled turn
// keeps the counts reached before cancellation; a turn that ends in an error,
// was cancelled before its prefill completed, decodes several candidates or
// runs a benchmark decode is unavailable. Turns on one conversation must not
// overlap: an overlapping send can leave the earlier turn unavailable.
//
// Usage recorded by the latest final callback on this proxy, set before that
// callback runs. Read it during or after that callback and before
// stream_proxy_delete. A fresh proxy, a Session API stream and version 0 are
// unavailable; a reused proxy keeps the previous turn's usage until the next
// final callback, so never read it while that callback can run.
LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_get_usage(
    const void *callback_data, LiteRtLmNativeUsage *out_usage);

// Usage of the latest litert_lm_conversation_send_message or
// litert_lm_conversation_send_message_stream turn on conversation. Each send
// resets it, and it is set before the turn's final callback or before
// litert_lm_conversation_send_message returns.
LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_conversation_get_last_usage(
    const struct LiteRtLmConversation *conversation,
    LiteRtLmNativeUsage *out_usage);

#ifdef __cplusplus
}
#endif

#endif  // LITERT_LM_BRIDGE_H_
