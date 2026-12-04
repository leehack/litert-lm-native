#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "litert_lm_bridge.h"

static const LiteRtLmNativeUsage kUnavailableUsage = {
    sizeof(LiteRtLmNativeUsage), 0, -1, -1, -1};

typedef void (*stream_proxy_dart_callback_t)(
    void *callback_data,
    char *chunk,
    bool is_final,
    char *error_message);

#if defined(LITERT_LM_STREAM_CHUNK_API)
typedef struct LiteRtLmStreamChunk {
  const char *text;
  bool is_final;
  const char *error;
  int finish_reason;
  const LiteRtLmNativeUsage *usage;
} LiteRtLmStreamChunk;

const char *litert_lm_stream_chunk_get_text(
    const LiteRtLmStreamChunk *chunk) {
  return chunk == NULL ? NULL : chunk->text;
}

bool litert_lm_stream_chunk_is_final(const LiteRtLmStreamChunk *chunk) {
  return chunk != NULL && chunk->is_final;
}

const char *litert_lm_stream_chunk_get_error(
    const LiteRtLmStreamChunk *chunk) {
  return chunk == NULL ? NULL : chunk->error;
}

#if defined(LITERT_LM_FINISH_REASON_API)
int litert_lm_native_stream_chunk_get_finish_reason(
    const LiteRtLmStreamChunk *chunk) {
  return chunk == NULL ? 0 : chunk->finish_reason;
}
#endif

#if defined(LITERT_LM_USAGE_API)
LiteRtLmNativeUsage litert_lm_native_stream_chunk_usage(
    const LiteRtLmStreamChunk *chunk) {
  return chunk == NULL || chunk->usage == NULL ? kUnavailableUsage
                                               : *chunk->usage;
}
#endif

typedef void (*stream_proxy_upstream_callback_t)(
    void *callback_data,
    const LiteRtLmStreamChunk *chunk);
#else
typedef stream_proxy_dart_callback_t stream_proxy_upstream_callback_t;
#endif

struct LiteRtLmConversation {
  LiteRtLmNativeUsage usage;
};

#if defined(LITERT_LM_USAGE_API)
LiteRtLmNativeUsage litert_lm_native_conversation_usage(
    const struct LiteRtLmConversation *conversation) {
  return conversation->usage;
}
#endif

void *stream_proxy_create(
    stream_proxy_dart_callback_t dart_callback,
    void *dart_data,
    stream_proxy_upstream_callback_t *out_proxy_callback);
void stream_proxy_delete(void *callback_data);
void stream_proxy_free_string(char *value);
int32_t stream_proxy_callback_abi_version(void);
int32_t stream_proxy_finish_reason_abi_version(void);
int32_t stream_proxy_get_finish_reason(const void *callback_data);

typedef struct callback_result {
  char *chunk;
  bool is_final;
  char *error;
  const void *proxy_data;
  int32_t finish_reason_in_callback;
  int32_t usage_status_in_callback;
  LiteRtLmNativeUsage usage_in_callback;
} callback_result_t;

static void capture_callback(
    void *callback_data,
    char *chunk,
    bool is_final,
    char *error_message) {
  callback_result_t *result = (callback_result_t *)callback_data;
  result->chunk = chunk;
  result->is_final = is_final;
  result->error = error_message;
  result->finish_reason_in_callback =
      stream_proxy_get_finish_reason(result->proxy_data);
  result->usage_in_callback.struct_size = sizeof(LiteRtLmNativeUsage);
  result->usage_status_in_callback =
      stream_proxy_get_usage(result->proxy_data, &result->usage_in_callback);
}

static int validate_result(
    callback_result_t *result,
    const char *chunk,
    bool is_final,
    const char *error) {
  if (result->is_final != is_final) {
    return 1;
  }
  if ((result->chunk == NULL) != (chunk == NULL)) {
    return 2;
  }
  if (chunk != NULL && strcmp(result->chunk, chunk) != 0) {
    return 3;
  }
  if ((result->error == NULL) != (error == NULL)) {
    return 4;
  }
  if (error != NULL && strcmp(result->error, error) != 0) {
    return 5;
  }
  stream_proxy_free_string(result->chunk);
  stream_proxy_free_string(result->error);
  return 0;
}

static void *create_proxy(
    callback_result_t *result,
    stream_proxy_upstream_callback_t *proxy_callback) {
  memset(result, 0, sizeof(*result));
  *proxy_callback = NULL;
  void *proxy_data = stream_proxy_create(
      capture_callback,
      result,
      proxy_callback);
  result->proxy_data = proxy_data;
  return proxy_data;
}

#if defined(LITERT_LM_STREAM_CHUNK_API)
// Streams a text chunk and then a final chunk, both carrying `wire_reason`.
// Returns the reported finish reason, which must already be visible inside
// the final callback, or a negative failure code.
static int32_t final_finish_reason(int wire_reason, bool is_error) {
  callback_result_t result;
  stream_proxy_upstream_callback_t proxy_callback;
  void *proxy_data = create_proxy(&result, &proxy_callback);
  if (proxy_data == NULL || proxy_callback == NULL) {
    return -100;
  }

  const LiteRtLmStreamChunk text = {
      .text = "partial",
      .is_final = false,
      .error = NULL,
      .finish_reason = wire_reason,
  };
  proxy_callback(proxy_data, &text);
  int32_t before_final = stream_proxy_get_finish_reason(proxy_data);
  int status = validate_result(&result, "partial", false, NULL);

  const char *error = is_error ? "CANCELLED: Task cancelled" : NULL;
  const LiteRtLmStreamChunk final = {
      .text = NULL,
      .is_final = true,
      .error = error,
      .finish_reason = wire_reason,
  };
  proxy_callback(proxy_data, &final);
  int32_t after_final = stream_proxy_get_finish_reason(proxy_data);
  if (status == 0) {
    status = validate_result(&result, NULL, true, error);
  }
  int32_t in_callback = result.finish_reason_in_callback;
  stream_proxy_delete(proxy_data);

  if (status != 0) {
    return -200 - status;
  }
  if (before_final != 0) {
    return -300;
  }
  if (in_callback != after_final) {
    return -400;
  }
  return after_final;
}
#endif

static int check_finish_reasons(void) {
  if (stream_proxy_get_finish_reason(NULL) != 0) {
    return 20;
  }
#if defined(LITERT_LM_FINISH_REASON_API)
  if (stream_proxy_finish_reason_abi_version() != 1) {
    return 21;
  }
  static const struct {
    int wire_reason;
    bool is_error;
    int32_t expected;
  } cases[] = {
      {0, false, 0},   // Unknown: no decode was reported.
      {1, false, 1},   // Stop token.
      {2, false, 2},   // Output-token budget.
      {3, false, 3},   // Context window.
      {4, true, 4},    // Cancelled.
      {5, true, 5},    // Error.
      {6, false, 0},   // Unknown future value.
      {-1, false, 0},  // Corrupt value.
  };
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    if (final_finish_reason(cases[i].wire_reason, cases[i].is_error) !=
        cases[i].expected) {
      return 30 + (int)i;
    }
  }
#else
  if (stream_proxy_finish_reason_abi_version() != 0) {
    return 22;
  }
#if defined(LITERT_LM_STREAM_CHUNK_API)
  // Without the runtime patch a chunk value must not leak through.
  if (final_finish_reason(2, false) != 0) {
    return 23;
  }
#endif
#endif
  return 0;
}

static bool same_usage(const LiteRtLmNativeUsage *a, const LiteRtLmNativeUsage *b) {
  return a->struct_size == b->struct_size && a->flags == b->flags &&
         a->prompt_tokens == b->prompt_tokens &&
         a->completion_tokens == b->completion_tokens &&
         a->cached_prompt_tokens == b->cached_prompt_tokens;
}

static int32_t read_usage(const void *proxy_data, LiteRtLmNativeUsage *usage) {
  memset(usage, 0x5a, sizeof(*usage));
  usage->struct_size = sizeof(LiteRtLmNativeUsage);
  return stream_proxy_get_usage(proxy_data, usage);
}

#if defined(LITERT_LM_STREAM_CHUNK_API)
// Streams a text chunk and a final chunk carrying `final_usage`. Returns 0 when
// the proxy reports `expected` (unavailable unless the runtime reported it)
// inside the final callback and after it, and nothing before it.
static int check_stream_usage(const LiteRtLmNativeUsage *final_usage,
                              const LiteRtLmNativeUsage *expected) {
  callback_result_t result;
  stream_proxy_upstream_callback_t proxy_callback;
  void *proxy_data = create_proxy(&result, &proxy_callback);
  if (proxy_data == NULL || proxy_callback == NULL) {
    return 1;
  }
  LiteRtLmNativeUsage usage;
  int status = 0;
  if (read_usage(proxy_data, &usage) != 0 || !same_usage(&usage, &kUnavailableUsage)) {
    status = 2;
  }
  const LiteRtLmStreamChunk text = {"partial", false, NULL, 0, final_usage};
  proxy_callback(proxy_data, &text);
  if (status == 0 && validate_result(&result, "partial", false, NULL) != 0) {
    status = 3;
  }
  if (status == 0 && (read_usage(proxy_data, &usage) != 0 ||
                      !same_usage(&usage, &kUnavailableUsage))) {
    status = 4;
  }
  const LiteRtLmStreamChunk final = {NULL, true, NULL, 1, final_usage};
  proxy_callback(proxy_data, &final);
  int32_t expected_status = expected->flags & LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE ? 1 : 0;
  if (status == 0 && validate_result(&result, NULL, true, NULL) != 0) {
    status = 5;
  }
  if (status == 0 && (result.usage_status_in_callback != expected_status ||
                      !same_usage(&result.usage_in_callback, expected))) {
    status = 6;
  }
  if (status == 0 && (read_usage(proxy_data, &usage) != expected_status ||
                      !same_usage(&usage, expected))) {
    status = 7;
  }
  stream_proxy_delete(proxy_data);
  return status;
}
#endif

static int check_usage(void) {
  if (litert_lm_native_usage_struct_size() != 32 ||
      sizeof(LiteRtLmNativeUsage) != 32) {
    return 40;
  }
  const LiteRtLmNativeUsage available = {
      sizeof(LiteRtLmNativeUsage), LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE, 12, 5, -1};
  LiteRtLmNativeUsage usage;
  if (read_usage(NULL, &usage) != 0 || !same_usage(&usage, &kUnavailableUsage)) {
    return 41;
  }
  if (stream_proxy_get_usage(NULL, NULL) != 0 ||
      litert_lm_native_conversation_get_last_usage(NULL, NULL) != 0) {
    return 42;
  }
  struct LiteRtLmConversation conversation = {available};
  // A caller struct of another size is never written.
  for (uint32_t size = 0; size <= 2 * sizeof(LiteRtLmNativeUsage); size += 8) {
    if (size == sizeof(LiteRtLmNativeUsage)) {
      continue;
    }
    LiteRtLmNativeUsage sentinel;
    memset(&sentinel, 0x5a, sizeof(sentinel));
    sentinel.struct_size = size;
    LiteRtLmNativeUsage untouched = sentinel;
    if (litert_lm_native_conversation_get_last_usage(&conversation, &sentinel) != 0 ||
        memcmp(&sentinel, &untouched, sizeof(sentinel)) != 0) {
      return 43;
    }
  }
  usage.struct_size = sizeof(LiteRtLmNativeUsage);
  int32_t conversation_status =
      litert_lm_native_conversation_get_last_usage(&conversation, &usage);
#if defined(LITERT_LM_USAGE_API)
  if (litert_lm_native_usage_abi_version() != 1) {
    return 44;
  }
  if (conversation_status != 1 || !same_usage(&usage, &available)) {
    return 45;
  }
  conversation.usage = kUnavailableUsage;
  conversation.usage.prompt_tokens = 3;
  if (litert_lm_native_conversation_get_last_usage(&conversation, &usage) != 0 ||
      !same_usage(&usage, &kUnavailableUsage)) {
    return 46;
  }
  LiteRtLmNativeUsage wrong_runtime_size = available;
  wrong_runtime_size.struct_size = 24;
  const struct {
    const LiteRtLmNativeUsage *reported;
    const LiteRtLmNativeUsage *expected;
  } cases[] = {
      {&available, &available},
      {&kUnavailableUsage, &kUnavailableUsage},
      {NULL, &kUnavailableUsage},
  };
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    int status = check_stream_usage(cases[i].reported, cases[i].expected);
    if (status != 0) {
      return 50 + 10 * (int)i + status;
    }
  }
  if (check_stream_usage(&wrong_runtime_size, &kUnavailableUsage) != 0) {
    return 47;
  }
#else
  if (litert_lm_native_usage_abi_version() != 0) {
    return 44;
  }
  if (conversation_status != 0 || !same_usage(&usage, &kUnavailableUsage)) {
    return 45;
  }
#if defined(LITERT_LM_STREAM_CHUNK_API)
  // Without the runtime patch a chunk value must not leak through.
  if (check_stream_usage(&available, &kUnavailableUsage) != 0) {
    return 46;
  }
#endif
#endif
  return 0;
}

int main(void) {
  if (litert_lm_native_text_lora_abi_version() != 1) {
    return 24;
  }
#if defined(LITERT_LM_TEXT_LORA_SUPPORTED) && LITERT_LM_TEXT_LORA_SUPPORTED == 1
  if (litert_lm_native_supports_text_lora() != 1) {
    return 25;
  }
#else
  if (litert_lm_native_supports_text_lora() != 0) {
    return 25;
  }
#endif
#if defined(LITERT_LM_IN_PROCESS_LITERT)
  if (litert_lm_native_in_process_litert_abi_version() != 1) {
    return 8;
  }
#else
  if (litert_lm_native_in_process_litert_abi_version() != 0) {
    return 8;
  }
#endif
#if defined(LITERT_LM_STREAM_CHUNK_API)
  if (stream_proxy_callback_abi_version() != 2) {
    return 9;
  }
#else
  if (stream_proxy_callback_abi_version() != 1) {
    return 9;
  }
#endif

  callback_result_t result;
  stream_proxy_upstream_callback_t proxy_callback;
  void *proxy_data = create_proxy(&result, &proxy_callback);
  if (proxy_data == NULL || proxy_callback == NULL) {
    return 10;
  }

#if defined(LITERT_LM_STREAM_CHUNK_API)
  const LiteRtLmStreamChunk chunk = {
      .text = "hello",
      .is_final = true,
      .error = "test-error",
      .finish_reason = 0,
      .usage = NULL,
  };
  proxy_callback(proxy_data, &chunk);
#else
  proxy_callback(proxy_data, "hello", true, "test-error");
#endif

  int status = validate_result(&result, "hello", true, "test-error");
  if (status == 0 && stream_proxy_get_finish_reason(proxy_data) != 0) {
    status = 11;
  }
  stream_proxy_delete(proxy_data);
  if (status != 0) {
    return status;
  }
  status = check_finish_reasons();
  return status != 0 ? status : check_usage();
}
