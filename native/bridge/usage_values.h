#ifndef LITERT_LM_NATIVE_USAGE_VALUES_H_
#define LITERT_LM_NATIVE_USAGE_VALUES_H_

#include <stdint.h>

enum {
  // prompt_tokens and completion_tokens hold the turn's exact counts. When
  // clear, every count is -1.
  LITERT_LM_NATIVE_USAGE_FLAG_AVAILABLE = 1u << 0,
  // cached_prompt_tokens holds an exact KV-cache reuse count. Never set by
  // usage ABI version 1, which reports cached_prompt_tokens as -1.
  LITERT_LM_NATIVE_USAGE_FLAG_CACHED_PROMPT_TOKENS_AVAILABLE = 1u << 1,
};

// 32 bytes with no padding on every supported ABI. Callers set struct_size to
// sizeof(LiteRtLmNativeUsage) before passing it to a usage getter.
typedef struct LiteRtLmNativeUsage {
  uint32_t struct_size;
  uint32_t flags;
  int64_t prompt_tokens;
  int64_t completion_tokens;
  int64_t cached_prompt_tokens;
} LiteRtLmNativeUsage;

#endif
