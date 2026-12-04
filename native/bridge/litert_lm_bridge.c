#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

#include "litert_lm_bridge.h"

// LiteRtLmBridge hosts downstream FFI bridge helpers. The stream_proxy_* exports
// preserve the legacy four-field callback ABI used by downstream FFI clients.
// LiteRT-LM 0.15 changed its upstream callback to an opaque stream chunk, so
// runtime builds and wrappers for 0.15+ define LITERT_LM_STREAM_CHUNK_API and
// translate that chunk back to the stable downstream callback here.
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <dlfcn.h>
#endif

LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_callback_abi_version(void) {
#if defined(LITERT_LM_STREAM_CHUNK_API)
  return 2;
#else
  return 1;
#endif
}

#if defined(LITERT_LM_FINISH_REASON_API) && !defined(LITERT_LM_STREAM_CHUNK_API)
#error "LITERT_LM_FINISH_REASON_API requires LITERT_LM_STREAM_CHUNK_API"
#endif

#if defined(LITERT_LM_USAGE_API) && !defined(LITERT_LM_STREAM_CHUNK_API)
#error "LITERT_LM_USAGE_API requires LITERT_LM_STREAM_CHUNK_API"
#endif

// Finish-reason wire values returned by stream_proxy_get_finish_reason.
enum {
  STREAM_PROXY_FINISH_REASON_UNKNOWN = 0,
  STREAM_PROXY_FINISH_REASON_STOP = 1,
  STREAM_PROXY_FINISH_REASON_LENGTH = 2,
  STREAM_PROXY_FINISH_REASON_CONTEXT_EXHAUSTED = 3,
  STREAM_PROXY_FINISH_REASON_CANCELLED = 4,
  STREAM_PROXY_FINISH_REASON_ERROR = 5,
};

// 0 means this runtime never reports a finish reason; consumers must not
// infer one. 1 means a conversation stream's final callback carries one.
LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_finish_reason_abi_version(void) {
#if defined(LITERT_LM_FINISH_REASON_API)
  return 1;
#else
  return 0;
#endif
}

typedef void (*stream_proxy_dart_callback_t)(
    void *callback_data,
    char *chunk,
    bool is_final,
    char *error_message);

#if defined(LITERT_LM_STREAM_CHUNK_API)
typedef struct LiteRtLmStreamChunk LiteRtLmStreamChunk;

#if defined(LITERT_LM_C_API_V1)
// C API 1.0 returns a status code and writes results through out parameters.
extern int litert_lm_stream_chunk_get_text(
    const LiteRtLmStreamChunk *chunk, const char **out_text);
extern int litert_lm_stream_chunk_is_final(
    const LiteRtLmStreamChunk *chunk, bool *out_is_final);
extern int litert_lm_stream_chunk_get_error(
    const LiteRtLmStreamChunk *chunk, const char **out_error);
#else
extern const char *litert_lm_stream_chunk_get_text(
    const LiteRtLmStreamChunk *chunk);
extern bool litert_lm_stream_chunk_is_final(
    const LiteRtLmStreamChunk *chunk);
extern const char *litert_lm_stream_chunk_get_error(
    const LiteRtLmStreamChunk *chunk);
#endif
#if defined(LITERT_LM_FINISH_REASON_API)
// Defined in the runtime by stream_finish_reason_v020.patch.
extern int litert_lm_native_stream_chunk_get_finish_reason(
    const LiteRtLmStreamChunk *chunk);
#endif
#if defined(LITERT_LM_USAGE_API)
// Defined in the runtime by stream_usage_v0201.patch.
extern LiteRtLmNativeUsage litert_lm_native_stream_chunk_usage(
    const LiteRtLmStreamChunk *chunk);
extern LiteRtLmNativeUsage litert_lm_native_conversation_usage(
    const struct LiteRtLmConversation *conversation);
#endif

typedef void (*stream_proxy_upstream_callback_t)(
    void *callback_data,
    const LiteRtLmStreamChunk *chunk);
#else
typedef stream_proxy_dart_callback_t stream_proxy_upstream_callback_t;
#endif

typedef struct stream_proxy_context {
  stream_proxy_dart_callback_t dart_callback;
  void *dart_data;
  int32_t finish_reason;
  atomic_int allocation_failure;
  LiteRtLmNativeUsage usage;
  // Published after usage so a read racing the first final callback sees
  // either no usage or all of it.
  atomic_int usage_ready;
} stream_proxy_context_t;

static LiteRtLmNativeUsage stream_proxy_unavailable_usage(void) {
  LiteRtLmNativeUsage usage = {sizeof(LiteRtLmNativeUsage), 0, -1, -1, -1};
  return usage;
}

static char *stream_proxy_copy_string(const char *value) {
  if (value == NULL) {
    return NULL;
  }

  size_t length = strlen(value) + 1;
  char *copy = (char *)malloc(length);
  if (copy == NULL) {
    return NULL;
  }
  memcpy(copy, value, length);
  return copy;
}

#if defined(LITERT_LM_STREAM_CHUNK_API)
static void stream_proxy_forward(
    void *callback_data,
    const LiteRtLmStreamChunk *stream_chunk) {
  stream_proxy_context_t *context =
      (stream_proxy_context_t *)callback_data;
  if (context == NULL || context->dart_callback == NULL) {
    return;
  }

  const char *chunk = NULL;
  const char *error_message = NULL;
  bool is_final = false;
  if (stream_chunk != NULL) {
#if defined(LITERT_LM_C_API_V1)
    // A non-NULL chunk cannot fail; each output keeps its default if it does.
    (void)litert_lm_stream_chunk_get_text(stream_chunk, &chunk);
    (void)litert_lm_stream_chunk_get_error(stream_chunk, &error_message);
    (void)litert_lm_stream_chunk_is_final(stream_chunk, &is_final);
#else
    chunk = litert_lm_stream_chunk_get_text(stream_chunk);
    error_message = litert_lm_stream_chunk_get_error(stream_chunk);
    is_final = litert_lm_stream_chunk_is_final(stream_chunk);
#endif
  }
#if defined(LITERT_LM_FINISH_REASON_API)
  // Stored before the final callback so a consumer reading it after that
  // callback (or after a message posted from it) observes the value.
  if (is_final) {
    int reason = litert_lm_native_stream_chunk_get_finish_reason(stream_chunk);
    context->finish_reason =
        reason >= STREAM_PROXY_FINISH_REASON_UNKNOWN &&
                reason <= STREAM_PROXY_FINISH_REASON_ERROR
            ? reason
            : STREAM_PROXY_FINISH_REASON_UNKNOWN;
  }
#endif
#if defined(LITERT_LM_USAGE_API)
  if (is_final) {
    context->usage = litert_lm_native_stream_chunk_usage(stream_chunk);
    atomic_store_explicit(&context->usage_ready, 1, memory_order_release);
  }
#endif

  char *chunk_copy = stream_proxy_copy_string(chunk);
  char *error_copy = stream_proxy_copy_string(error_message);
  if ((chunk != NULL && chunk_copy == NULL) ||
      (error_message != NULL && error_copy == NULL)) {
    atomic_store_explicit(&context->allocation_failure, 1, memory_order_release);
  }
  context->dart_callback(
      context->dart_data,
      chunk_copy,
      is_final,
      error_copy);
}
#else
static void stream_proxy_forward(
    void *callback_data,
    char *chunk,
    bool is_final,
    char *error_message) {
  stream_proxy_context_t *context =
      (stream_proxy_context_t *)callback_data;
  if (context == NULL || context->dart_callback == NULL) {
    return;
  }

  char *chunk_copy = stream_proxy_copy_string(chunk);
  char *error_copy = stream_proxy_copy_string(error_message);
  if ((chunk != NULL && chunk_copy == NULL) ||
      (error_message != NULL && error_copy == NULL)) {
    atomic_store_explicit(&context->allocation_failure, 1, memory_order_release);
  }
  context->dart_callback(
      context->dart_data,
      chunk_copy,
      is_final,
      error_copy);
}
#endif

LITERT_LM_BRIDGE_EXPORT void *stream_proxy_load_global(const char *path) {
  if (path == NULL) {
    return NULL;
  }

#if defined(_WIN32)
  return (void *)LoadLibraryA(path);
#else
  return dlopen(path, RTLD_NOW | RTLD_GLOBAL);
#endif
}

LITERT_LM_BRIDGE_EXPORT void *stream_proxy_create(
    stream_proxy_dart_callback_t dart_callback,
    void *dart_data,
    stream_proxy_upstream_callback_t *out_proxy_callback) {
  if (dart_callback == NULL || out_proxy_callback == NULL) {
    return NULL;
  }

  stream_proxy_context_t *context =
      (stream_proxy_context_t *)calloc(1, sizeof(stream_proxy_context_t));
  if (context == NULL) {
    return NULL;
  }

  atomic_init(&context->allocation_failure, 0);
  atomic_init(&context->usage_ready, 0);
  context->dart_callback = dart_callback;
  context->dart_data = dart_data;
  *out_proxy_callback = stream_proxy_forward;
  return context;
}

// Returns the finish reason recorded by the latest final callback on this
// proxy. A fresh proxy, a NULL context or ABI version 0 returns UNKNOWN; a
// reused proxy keeps the previous turn's value until the next final callback.
// A turn whose final callback races another message sent on the same
// conversation may report UNKNOWN.
LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_get_finish_reason(
    const void *callback_data) {
  if (callback_data == NULL) {
    return STREAM_PROXY_FINISH_REASON_UNKNOWN;
  }
  return ((const stream_proxy_context_t *)callback_data)->finish_reason;
}

LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_allocation_failure_abi_version(void) {
  return 1;
}

LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_has_allocation_failure(
    const void *callback_data) {
  if (callback_data == NULL) {
    return 1;
  }
  const stream_proxy_context_t *context = callback_data;
  return atomic_load_explicit(&context->allocation_failure, memory_order_acquire);
}

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_in_process_litert_abi_version(void) {
#if defined(LITERT_LM_IN_PROCESS_LITERT)
  return 1;
#else
  return 0;
#endif
}

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_text_lora_abi_version(void) {
  return 1;
}

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_supports_text_lora(void) {
#if defined(LITERT_LM_TEXT_LORA_SUPPORTED) && LITERT_LM_TEXT_LORA_SUPPORTED == 1
  return 1;
#else
  return 0;
#endif
}

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_usage_abi_version(void) {
#if defined(LITERT_LM_USAGE_API)
  return 1;
#else
  return 0;
#endif
}

LITERT_LM_BRIDGE_EXPORT uint32_t litert_lm_native_usage_struct_size(void) {
  return sizeof(LiteRtLmNativeUsage);
}

static int32_t stream_proxy_write_usage(
    LiteRtLmNativeUsage *out_usage, LiteRtLmNativeUsage usage) {
  if (out_usage == NULL || out_usage->struct_size != sizeof(LiteRtLmNativeUsage)) {
    return 0;
  }
  if ((usage.flags & LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE) == 0 ||
      usage.struct_size != sizeof(LiteRtLmNativeUsage)) {
    usage = stream_proxy_unavailable_usage();
  }
  *out_usage = usage;
  return usage.flags & LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE ? 1 : 0;
}

LITERT_LM_BRIDGE_EXPORT int32_t stream_proxy_get_usage(
    const void *callback_data, LiteRtLmNativeUsage *out_usage) {
#if defined(LITERT_LM_USAGE_API)
  const stream_proxy_context_t *context = callback_data;
  if (context != NULL &&
      atomic_load_explicit(&context->usage_ready, memory_order_acquire)) {
    return stream_proxy_write_usage(out_usage, context->usage);
  }
#else
  (void)callback_data;
#endif
  return stream_proxy_write_usage(out_usage, stream_proxy_unavailable_usage());
}

LITERT_LM_BRIDGE_EXPORT int32_t litert_lm_native_conversation_get_last_usage(
    const struct LiteRtLmConversation *conversation,
    LiteRtLmNativeUsage *out_usage) {
#if defined(LITERT_LM_USAGE_API)
  if (conversation != NULL) {
    return stream_proxy_write_usage(
        out_usage, litert_lm_native_conversation_usage(conversation));
  }
#else
  (void)conversation;
#endif
  return stream_proxy_write_usage(out_usage, stream_proxy_unavailable_usage());
}

LITERT_LM_BRIDGE_EXPORT void stream_proxy_delete(void *callback_data) {
  free(callback_data);
}

LITERT_LM_BRIDGE_EXPORT void stream_proxy_free_string(char *value) {
  free(value);
}
