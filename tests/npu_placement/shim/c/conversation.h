#pragma once
#ifdef __cplusplus
extern "C" {
#endif
typedef struct LiteRtLmEngine LiteRtLmEngine;
typedef struct LiteRtLmEngineSettings LiteRtLmEngineSettings;
typedef struct LiteRtLmConversation LiteRtLmConversation;
typedef struct LiteRtLmConversationOptionalArgs
    LiteRtLmConversationOptionalArgs;
typedef struct LiteRtLmJsonResponse LiteRtLmJsonResponse;
typedef struct LiteRtLmStreamChunk LiteRtLmStreamChunk;
typedef void (*LiteRtLmStreamCallback)(void *, const LiteRtLmStreamChunk *);
typedef enum {
  kLiteRtLmStatusOk = 0,
  kLiteRtLmStatusInvalidArgument = 3,
  kLiteRtLmStatusUnimplemented = 12
} LiteRtLmStatusCode;
LiteRtLmStatusCode litert_lm_engine_create(const LiteRtLmEngineSettings *,
                                           LiteRtLmEngine **);
LiteRtLmStatusCode litert_lm_conversation_send_message(
    LiteRtLmConversation *, const char *, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmJsonResponse **);
LiteRtLmStatusCode litert_lm_conversation_send_message_stream(
    LiteRtLmConversation *, const char *, const char *,
    const LiteRtLmConversationOptionalArgs *, LiteRtLmStreamCallback, void *);
#ifdef __cplusplus
}
#endif
